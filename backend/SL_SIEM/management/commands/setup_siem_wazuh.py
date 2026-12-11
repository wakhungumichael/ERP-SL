import getpass
from contextlib import nullcontext
import json
import os
from pathlib import Path
import tempfile
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from Platform_Core.audit import log_business_event
from Platform_Core.credentials import encrypt_credential
from SL_SIEM.account_setup import API, Provisioner, SetupError, bootstrap_over_ssh, indexer_role, manager_policy, new_plan
from SL_SIEM.models import WazuhConnection
from SL_SIEM.indexer_mapping import exclusion_users


class Command(BaseCommand):
    help = 'Preview or create new read-only Wazuh service accounts and save encrypted local credentials. Existing users and roles are preserved.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--profile', help='Connection profile name or UUID; defaults to the active profile.')
        parser.add_argument('--apply', action='store_true', help='Create the displayed scoped accounts and save them locally.')
        parser.add_argument('--check-network', action='store_true', help='Check both API routes and HTTPS without credentials, SSH login or account changes.')
        parser.add_argument('--test-existing-ssh', action='store_true', help='Retrieve existing SSH-accessible administrator credentials and test read access without provisioning or saving passwords.')
        parser.add_argument('--dedicated', action='store_true', help='Confirm this Wazuh environment belongs only to the selected organization.')
        parser.add_argument('--include-vulnerabilities', action='store_true', help='Include read-only access to the configured vulnerability state index in the newly created reader role.')
        parser.add_argument('--exclude-own-index', action='store_true', help='Authorize replacing only the default own_index users wildcard with an exact exclusion for the newly generated Indexer reader; all other usernames retain their mapping.')
        parser.add_argument('--ssh', help='Retrieve configured Docker bootstrap credentials over verified SSH without displaying them.')
        parser.add_argument('--ssh-port', type=int, default=22)
        parser.add_argument('--manager-container', default='single-node-wazuh.manager-1')

    def handle(self, *args, **options):
        profiles = WazuhConnection.objects.select_related('tenant').filter(tenant__code=options['tenant_code'])
        if options.get('profile'):
            connection = profiles.filter(name__iexact=options['profile']).first()
            if connection is None:
                try:
                    profile_id = uuid.UUID(options['profile'])
                except ValueError:
                    profile_id = None
                if profile_id:
                    connection = profiles.filter(pk=profile_id).first()
        else:
            connection = profiles.filter(is_active=True).first()
        if not connection or not connection.tenant.is_active or connection.tenant.status != 'active':
            raise CommandError('Save the API URLs and trusted certificates in an active Wazuh profile first.')
        if not connection.ca_certificate:
            raise CommandError('Configure verified trusted certificates before creating accounts.')
        vulnerability_pattern = connection.vulnerability_index_pattern if options.get('include_vulnerabilities') else None
        plan = new_plan(connection.tenant.code, connection.index_pattern, vulnerability_pattern)
        if options.get('exclude_own_index'):
            plan['exclude_own_index'] = True
            plan['own_index_users_backup'] = ['*']
            plan['own_index_users_after'] = exclusion_users(plan['indexer_user'])
        self.stdout.write('Organization: ' + connection.tenant.name)
        self.stdout.write('Connection profile: ' + connection.name + (' (active)' if connection.is_active else ' (inactive)'))
        self.stdout.write('Manager: new user and role granting only agent inventory read access; reuse an exact existing policy or create one if absent.')
        self.stdout.write(json.dumps(manager_policy()))
        self.stdout.write('Indexer: new user and role granting read access only to ' + connection.index_pattern)
        self.stdout.write(json.dumps(indexer_role(connection.index_pattern, vulnerability_pattern)))
        if plan.get('exclude_own_index'):
            self.stdout.write('Authorized own_index mapping change: replace default users=[*] with a pattern excluding ONLY ' + plan['indexer_user'] + '. All other usernames retain their existing mapping. No role permissions will be relaxed.')
            self.stdout.write('If setup fails, cleanup will delete the new user before attempting to restore the original users mapping.')
        if options.get('check_network'):
            if options['apply']:
                raise CommandError('Run --check-network separately from --apply.')
            self.check_network(connection)
            return
        if options.get('test_existing_ssh'):
            if not options.get('ssh'):
                raise CommandError('Use --test-existing-ssh with --ssh siem@siem.afa.go.ke.')
            if options['apply'] or options['dedicated'] or options['exclude_own_index']:
                raise CommandError('--test-existing-ssh is read-only and cannot be combined with --apply, --dedicated or --exclude-own-index.')
            self.test_existing_over_ssh(connection, options['ssh'], options['ssh_port'], options['manager_container'])
            return
        if not options['apply']:
            self.stdout.write('Preview only. Use --apply --dedicated to create new scoped accounts. No server requests were made.')
            return
        if not options['dedicated']:
            raise CommandError('Use --dedicated only after confirming the Wazuh environment belongs exclusively to this organization.')
        if not 1 <= options['ssh_port'] <= 65535:
            raise CommandError('SSH port must be between 1 and 65535.')
        if connection.manager_password_encrypted or connection.indexer_password_encrypted:
            raise CommandError('Existing saved API credentials were preserved. Use the connection form to test or update them.')
        # Fail before asking for SSH/sudo passwords or creating recovery files.
        self.check_network(connection)
        # Check local encryption before any production writes. The recovery record
        # contains only generated reader passwords, never administrator credentials.
        encrypted = encrypt_credential(json.dumps(plan), context=f'wazuh:{connection.tenant_id}:account-setup')
        directory = Path(settings.BASE_DIR).parent / '.local' / 'wazuh'
        directory.mkdir(parents=True, exist_ok=True)
        recovery = directory / (plan['manager_user'] + '.encrypted')
        descriptor = os.open(recovery, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w', encoding='ascii') as handle:
            handle.write(encrypted)
        original_updated = connection.updated_at
        bootstrap = {}
        clients = []
        provisioner = None
        completed = False
        certificate_files = tempfile.TemporaryDirectory(prefix='sl-siem-account-tls-')
        try:
            if options['ssh']:
                bootstrap = bootstrap_over_ssh(options['ssh'], options['ssh_port'], options['manager_container'])
            else:
                for engine in ('manager', 'indexer'):
                    bootstrap[engine + '_user'] = input(engine.title() + ' API administrator username: ').strip()
                    bootstrap[engine + '_password'] = getpass.getpass(engine.title() + ' API administrator password (hidden): ')
                if not all(bootstrap.values()):
                    raise SetupError('Both administrator accounts are required.')
            # Retain the public trust bundle until any failure cleanup finishes.
            with nullcontext(certificate_files.name) as certificate_directory:
                bundle = Path(certificate_directory) / 'trusted.pem'
                bundle.write_text(connection.ca_certificate, encoding='ascii')
                def client(engine, user, password):
                    api = API(engine.title(), getattr(connection, engine + '_url'),
                        getattr(connection, engine + '_tls_server_name'), bundle, (user, password))
                    clients.append(api)
                    return api
                manager = client('manager', bootstrap['manager_user'], bootstrap['manager_password'])
                indexer = client('indexer', bootstrap['indexer_user'], bootstrap['indexer_password'])
                manager.login_manager()
                provisioner = Provisioner(manager, indexer, plan)
                self.stdout.write('Checking administrator permissions and proposed identity names...')
                provisioner.preflight()
                self.stdout.write('Creating the new scoped users and roles, and linking the verified inventory policy...')
                provisioner.create()
                manager_reader = client('manager', plan['manager_user'], plan['manager_password'])
                indexer_reader = client('indexer', plan['indexer_user'], plan['indexer_password'])
                self.stdout.write('Verifying effective roles, agent inventory and a bounded alert search...')
                provisioner.verify_readers(manager_reader, indexer_reader)
                with transaction.atomic():
                    current = WazuhConnection.objects.select_for_update().get(pk=connection.pk, tenant=connection.tenant)
                    if current.updated_at != original_updated:
                        raise SetupError('Local settings changed during setup. Newly created resources will be cleaned up; existing settings are preserved.')
                    for engine in ('manager', 'indexer'):
                        setattr(current, engine + '_user', plan[engine + '_user'])
                        setattr(current, engine + '_password_encrypted', encrypt_credential(plan[engine + '_password'],
                            context=f'wazuh:{connection.tenant_id}:{engine}'))
                    current.enabled = True
                    current.dedicated = True
                    if vulnerability_pattern:
                        current.vulnerabilities_enabled = True
                    current.last_test_at = timezone.now()
                    current.last_test_status = 'success'
                    current.last_test_message = 'New service accounts verified: Manager inventory and Indexer alert search succeeded. Run a manual import to load Wazuh alert events.'
                    current.save()
                    log_business_event(event_group='siem', event_type='siem.wazuh.service_accounts_created', tenant=current.tenant,
                        obj=current, note=current.last_test_message, metadata={'manager_user': current.manager_user,
                            'indexer_user': current.indexer_user, 'index_pattern': current.index_pattern,
                            'own_index_reader_excluded': plan.get('exclude_own_index') is True})
                completed = True
            self.stdout.write(self.style.SUCCESS('Wazuh service accounts created and saved encrypted for ' + connection.tenant.name + '.'))
            self.stdout.write('Manager account: ' + plan['manager_user'])
            self.stdout.write('Indexer account: ' + plan['indexer_user'])
            self.stdout.write('Open SIEM Integrations, test the saved connection, then import Wazuh alerts. Choose Wazuh data in the workspace to investigate imported events.')
        except (Exception, KeyboardInterrupt) as error:
            failed = provisioner.cleanup() if provisioner and not completed else []
            detail = str(error) if isinstance(error, SetupError) else 'Account setup could not finish; no administrator credentials were saved.'
            if failed:
                self.stderr.write('Cleanup needs review for newly generated resources: ' + json.dumps(failed))
            elif provisioner and provisioner.created and not completed:
                self.stderr.write('Cleanup completed for resources created by this attempt; existing policies were preserved.')
            self.stderr.write('Encrypted reader recovery record: ' + str(recovery))
            raise CommandError(detail) from None
        finally:
            bootstrap.clear()
            for api in clients:
                api.close()
            certificate_files.cleanup()

    def check_network(self, connection):
        self.stdout.write('Checking API reachability and HTTPS without API credentials...')
        failures = []
        with tempfile.TemporaryDirectory(prefix='sl-siem-network-tls-') as directory:
            bundle = Path(directory) / 'trusted.pem'
            bundle.write_text(connection.ca_certificate, encoding='ascii')
            for engine in ('manager', 'indexer'):
                api = None
                try:
                    api = API(engine.title(), getattr(connection, engine + '_url'),
                        getattr(connection, engine + '_tls_server_name'), bundle)
                    api.verify_transport()
                    self.stdout.write(engine.title() + ': API reachable; HTTPS verified. Authentication has not been tested.')
                except SetupError as error:
                    failures.append(str(error))
                except (OSError, ValueError):
                    failures.append(engine.title() + ': trusted certificate configuration could not be loaded.')
                finally:
                    if api:
                        api.close()
        if failures:
            raise CommandError('\n'.join(failures))

    def test_existing_over_ssh(self, connection, ssh_target, ssh_port, manager_container):
        self.check_network(connection)
        bootstrap = {}
        clients = []
        certificate_files = tempfile.TemporaryDirectory(prefix='sl-siem-existing-tls-')
        try:
            bootstrap = bootstrap_over_ssh(ssh_target, ssh_port, manager_container)
            with nullcontext(certificate_files.name) as certificate_directory:
                bundle = Path(certificate_directory) / 'trusted.pem'
                bundle.write_text(connection.ca_certificate, encoding='ascii')
                manager = API(
                    'Manager',
                    connection.manager_url,
                    connection.manager_tls_server_name,
                    bundle,
                    (bootstrap['manager_user'], bootstrap['manager_password']),
                )
                indexer = API(
                    'Indexer',
                    connection.indexer_url,
                    connection.indexer_tls_server_name,
                    bundle,
                    (bootstrap['indexer_user'], bootstrap['indexer_password']),
                )
                clients.extend((manager, indexer))
                manager.login_manager()
                manager.manager_items('GET', '/agents', params={'limit': 1})
                self.stdout.write('Manager: existing credentials authenticated and one bounded inventory request succeeded.')
                account = indexer.request('GET', '/_plugins/_security/api/account')
                roles = account.get('roles', []) if isinstance(account, dict) else []
                search = indexer.request(
                    'POST',
                    '/' + connection.index_pattern + '/_search',
                    json={'size': 1, '_source': False, 'query': {'match_all': {}}},
                )
                if not isinstance(search.get('hits', {}).get('hits'), list):
                    raise SetupError('Indexer existing credentials could not complete a bounded alert search.')
                self.stdout.write(
                    'Indexer: existing credentials authenticated and one bounded alert search succeeded.'
                )
                if roles:
                    self.stdout.write(
                        'Indexer account returned ' + str(len(roles)) + ' role mapping(s); ERP did not save or provision credentials.'
                    )
                else:
                    self.stdout.write(
                        'Indexer account returned no named role mappings; ERP did not save or provision credentials.'
                    )
        except (SetupError, Exception) as error:
            if isinstance(error, SetupError):
                detail = str(error)
            else:
                detail = 'Existing Wazuh credentials could not complete the read-only test.'
            raise CommandError(detail) from None
        finally:
            bootstrap.clear()
            for api in clients:
                api.close()
            certificate_files.cleanup()
