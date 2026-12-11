import getpass
from pathlib import Path
import tempfile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from Platform_Core.audit import log_business_event
from SL_SIEM.account_setup import API, SetupError, bootstrap_over_ssh
from SL_SIEM.models import WazuhConnection
from SL_SIEM.providers import WazuhProvider
from SL_SIEM.sca_access import ScaReaderAccess


class Command(BaseCommand):
    help = 'Verify the existing dedicated Manager reader and add a separate sca:read policy. No endpoint commands.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--ssh')
        parser.add_argument('--ssh-port', type=int, default=22)
        parser.add_argument('--manager-container', default='single-node-wazuh.manager-1')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        connection = WazuhConnection.objects.select_related('tenant').filter(tenant__code=options['tenant_code'],
            tenant__is_active=True, tenant__status='active', enabled=True, is_active=True, dedicated=True).first()
        if not connection or not connection.ca_certificate or not 1 <= options['ssh_port'] <= 65535:
            raise CommandError('Choose an active dedicated connection with saved reader credentials, verified TLS and a valid SSH port.')
        self.stdout.write('Organization: '+connection.tenant.name)
        self.stdout.write('Scope: a separate sca:read allow policy for the dedicated Manager reader only. Existing inventory policies, user credentials and global settings are preserved.')
        if not options['apply']:
            self.stdout.write('Preview only. Add --apply to verify and link the policy; no network requests were made.')
            return
        admin = reader = access = None
        bootstrap = {}
        try:
            with tempfile.TemporaryDirectory(prefix='sl-siem-sca-tls-') as directory:
                bundle = Path(directory)/'trusted.pem'
                bundle.write_text(connection.ca_certificate, encoding='ascii')
                try:
                    admin = API('Manager', connection.manager_url, connection.manager_tls_server_name, bundle)
                    admin.verify_transport()
                    if options['ssh']:
                        bootstrap = bootstrap_over_ssh(options['ssh'], options['ssh_port'], options['manager_container'])
                        credentials = (bootstrap['manager_user'], bootstrap['manager_password'])
                    else:
                        credentials = (input('Manager administrator username: ').strip(), getpass.getpass('Manager administrator password (hidden): '))
                    admin.session.auth = credentials
                    admin.login_manager()
                    with WazuhProvider(connection.tenant, connection=connection) as provider:
                        reader = API('Manager reader', connection.manager_url, connection.manager_tls_server_name, bundle, provider.manager_auth)
                        access = ScaReaderAccess(admin, reader, connection)
                        access.apply()
                        with transaction.atomic():
                            current = WazuhConnection.objects.select_for_update().get(pk=connection.pk)
                            if current.updated_at != connection.updated_at or not current.is_active:
                                raise SetupError('Connection settings changed. The new policy link will be rolled back.')
                            current.sca_enabled = True
                            current.save(update_fields=['sca_enabled', 'updated_at'])
                            log_business_event(event_group='siem', event_type='siem.wazuh.sca_access', tenant=current.tenant,
                                obj=current, note='Dedicated Manager reader SCA access verified; existing inventory policy and credentials preserved.')
                except (Exception, KeyboardInterrupt, SystemExit):
                    if access:
                        access.restore()
                    raise
                finally:
                    if reader:
                        reader.close()
                    if admin:
                        admin.close()
        except SetupError as error:
            raise CommandError(str(error)) from None
        finally:
            bootstrap.clear()
        self.stdout.write(self.style.SUCCESS('SCA read access verified and snapshot collection enabled. No endpoint commands were executed.'))
