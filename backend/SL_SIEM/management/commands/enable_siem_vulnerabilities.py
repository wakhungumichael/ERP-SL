import getpass
from pathlib import Path
import tempfile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from Platform_Core.audit import log_business_event
from SL_SIEM.account_setup import API, SetupError, bootstrap_over_ssh, indexer_role
from SL_SIEM.models import WazuhConnection
from SL_SIEM.providers import WazuhProvider
from SL_SIEM.vulnerability_access import VulnerabilityReaderAccess


class Command(BaseCommand):
    help = 'Preview or enable vulnerability reads for an existing dedicated SL SIEM Indexer reader. Passwords stay hidden.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--ssh')
        parser.add_argument('--ssh-port', type=int, default=22)
        parser.add_argument('--manager-container', default='single-node-wazuh.manager-1')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        connection = WazuhConnection.objects.select_related('tenant').filter(tenant__code=options['tenant_code'],
            tenant__is_active=True, tenant__status='active', enabled=True, is_active=True, dedicated=True).first()
        if not connection or not connection.ca_certificate:
            raise CommandError('An active dedicated connection with verified TLS and saved reader credentials is required.')
        if not 1 <= options['ssh_port'] <= 65535:
            raise CommandError('Choose a valid SSH port.')
        expected = indexer_role(connection.index_pattern, connection.vulnerability_index_pattern)
        self.stdout.write('Organization: '+connection.tenant.name)
        self.stdout.write('Scope: read only '+', '.join(expected['index_permissions'][0]['index_patterns']))
        self.stdout.write('Only the existing, independently assigned SL SIEM reader role may be extended. No new accounts or global mappings are changed.')
        if not options['apply']:
            self.stdout.write('Preview only. Add --apply to verify and update the dedicated role; no requests were made.')
            return
        admin = reader = None
        bootstrap = {}
        access = None
        try:
            with tempfile.TemporaryDirectory(prefix='sl-siem-vulnerability-tls-') as directory:
                bundle = Path(directory)/'trusted.pem'
                bundle.write_text(connection.ca_certificate, encoding='ascii')
                try:
                    admin = API('Indexer', connection.indexer_url, connection.indexer_tls_server_name, bundle)
                    admin.verify_transport()
                    if options['ssh']:
                        bootstrap = bootstrap_over_ssh(options['ssh'], options['ssh_port'], options['manager_container'])
                        credentials = (bootstrap['indexer_user'], bootstrap['indexer_password'])
                    else:
                        credentials = (input('Indexer administrator username: ').strip(), getpass.getpass('Indexer administrator password (hidden): '))
                    admin.session.auth = credentials
                    with WazuhProvider(connection.tenant, connection=connection) as provider:
                        reader = API('Indexer reader', connection.indexer_url, connection.indexer_tls_server_name, bundle, provider.indexer_auth)
                        access = VulnerabilityReaderAccess(admin, reader, connection)
                        access.apply()
                        with transaction.atomic():
                            current = WazuhConnection.objects.select_for_update().get(pk=connection.pk)
                            if current.updated_at != connection.updated_at or not current.is_active:
                                raise SetupError('Connection settings changed. The permission change will be rolled back.')
                            current.vulnerabilities_enabled = True
                            current.save(update_fields=['vulnerabilities_enabled', 'updated_at'])
                            log_business_event(event_group='siem', event_type='siem.wazuh.vulnerability_access', tenant=current.tenant,
                                obj=current, metadata={'index_pattern': current.vulnerability_index_pattern},
                                note='Dedicated reader vulnerability state access verified; no user password or global mapping changed.')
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
        self.stdout.write(self.style.SUCCESS('Vulnerability state read access verified and collection enabled. Saved reader credentials were preserved.'))
