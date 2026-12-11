import base64
import json
from contextlib import nullcontext
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
import requests
import copy
import re

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.test import SimpleTestCase
from django.core.management.base import CommandError

from SL_SIEM.account_setup import API, Provisioner, SetupError, decrypt_bootstrap, indexer_role, manager_policy, new_plan
from SL_SIEM.bootstrap_remote import collect, inspect_environment
from SL_SIEM.management.commands.setup_siem_wazuh import Command
from Platform_Core.credentials import decrypt_credential
from SL_SIEM.indexer_mapping import OwnIndexExclusion, exclusion_users


class Manager:
    def __init__(self, plan):
        self.plan = plan
        self.mode = 'white'
        self.rows = {'policies': {}, 'roles': {}, 'users': {}}
        self.calls = []
        self.logged_in = False

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return {'data': {'rbac_mode': self.mode}, 'error': 0}

    def login_manager(self): self.logged_in = True

    def manager_items(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if path == '/agents': return []
        kind = path.split('/')[2]
        if method == 'GET':
            params = kwargs.get('params', {})
            if 'q' in params:
                field, value = params['q'].split('=', 1)
                return [row for row in self.rows[kind].values() if row.get(field) == value]
            key = {'policies': 'policy_ids', 'roles': 'role_ids', 'users': 'user_ids'}[kind]
            if key not in params:
                offset = params.get('offset', 0)
                return list(self.rows[kind].values())[offset:offset + params.get('limit', 100)]
            return [self.rows[kind][params[key]]]
        if method == 'DELETE':
            key = {'policies': 'policy_ids', 'roles': 'role_ids', 'users': 'user_ids'}[kind]
            self.rows[kind].pop(kwargs['params'][key], None)
            return []
        if path.endswith('/policies') and len(path.split('/')) == 5:
            self.rows['roles'][int(path.split('/')[3])]['policies'] = [kwargs['params']['policy_ids']]
            return []
        if path.endswith('/roles') and len(path.split('/')) == 5:
            self.rows['users'][int(path.split('/')[3])]['roles'] = [kwargs['params']['role_ids']]
            return []
        row = dict(kwargs['json'])
        if kind == 'policies' and any(existing['policy'] == row['policy'] for existing in self.rows[kind].values()):
            raise SetupError('Wazuh duplicate policy definition (4009).')
        row.pop('password', None)
        row['id'] = {'policies': 100, 'roles': 101, 'users': 102}[kind]
        if kind == 'users': row.update(roles=[], allow_run_as=False)
        if kind == 'roles': row['policies'] = []
        self.rows[kind][row['id']] = row
        return [row]


class Indexer:
    def __init__(self, plan):
        self.plan = plan
        self.rows = {}
        self.calls = []
        self.extra_roles = []

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if path == '/_plugins/_security/api/account':
            extras = list(self.extra_roles)
            mapping = self.rows.get(OwnIndexExclusion.path)
            if mapping and 'own_index' in extras:
                patterns = mapping['users']
                if patterns != ['*'] and not any(re.fullmatch(pattern[1:-1].replace(r'\z', r'\Z'), self.plan['indexer_user']) for pattern in patterns):
                    extras.remove('own_index')
            return {'roles': [self.plan['indexer_role'], *extras], 'backend_roles': []}
        if path.endswith('/_search'): return {'hits': {'hits': []}}
        if method == 'GET':
            if path not in self.rows: return None
            body = self.rows[path]
            if '/roles/' in path and body.get('index_permissions'):
                body = {**body, 'index_permissions': [
                    {**body['index_permissions'][0], 'dls': '', 'fls': [], 'masked_fields': []}]}
            return {path.rsplit('/', 1)[-1]: body}
        if method == 'PUT':
            self.rows[path] = kwargs['json']
            return {'status': 'CREATED'}
        if method == 'PATCH':
            # Match the Security REST API whitelist, not the underlying JSON
            # Patch library (which also accepts unsupported `test` operations).
            if any(op['op'] not in ('add', 'replace', 'remove') for op in kwargs['json']):
                raise SetupError('Indexer: HTTP 400. Unsupported patch operation.')
            updated = copy.deepcopy(self.rows[path])
            for operation in kwargs['json']:
                key = operation['path'].removeprefix('/')
                if operation['op'] == 'replace':
                    updated[key] = operation['value']
            self.rows[path] = updated
            return {'status': 'OK'}
        if method == 'DELETE':
            self.rows.pop(path, None)
            return {'status': 'OK'}


class AccountProvisioningTests(SimpleTestCase):
    def setUp(self):
        self.plan = new_plan('afa', 'wazuh-alerts-4.x-*')
        self.manager = Manager(self.plan)
        self.indexer = Indexer(self.plan)
        self.provisioner = Provisioner(self.manager, self.indexer, self.plan)

    def test_preflight_is_read_only_and_black_mode_never_creates_identities(self):
        self.provisioner.preflight()
        self.assertTrue(all(call[0] == 'GET' for call in self.manager.calls + self.indexer.calls))
        self.assertEqual(self.provisioner.created, [])
        self.manager.mode = 'black'
        with self.assertRaises(SetupError): self.provisioner.preflight()
        self.assertEqual(self.provisioner.created, [])

    def test_existing_identity_is_preserved(self):
        path = '/_plugins/_security/api/roles/' + self.plan['indexer_role']
        self.indexer.rows[path] = {'cluster_permissions': ['all']}
        with self.assertRaises(SetupError): self.provisioner.preflight()
        self.assertEqual(self.indexer.rows[path], {'cluster_permissions': ['all']})
        self.assertFalse(any(call[0] != 'GET' for call in self.manager.calls + self.indexer.calls))

    def test_existing_equivalent_policy_is_reused_and_never_deleted_by_cleanup(self):
        original = {'id': 7, 'name': 'agents_read_agents', 'policy': manager_policy(), 'roles': [1]}
        self.manager.rows['policies'][7] = original
        self.provisioner.preflight()
        self.assertEqual(self.provisioner.inventory_policy_id, 7)
        self.provisioner.create()
        self.assertEqual(self.manager.rows['roles'][101]['policies'], [7])
        self.assertFalse(any(call[0] == 'POST' and call[1] == '/security/policies' for call in self.manager.calls))
        self.assertEqual(self.provisioner.cleanup(), [])
        self.assertEqual(self.manager.rows['policies'], {7: original})
        self.assertFalse(any(call[0] == 'DELETE' and call[1] == '/security/policies' for call in self.manager.calls))

    def test_broad_existing_policy_is_not_reused_and_changed_policy_stops_before_writes(self):
        self.manager.rows['policies'][7] = {'id': 7, 'name': 'agents_read_agents',
            'policy': {**manager_policy(), 'actions': ['agent:read', 'agent:restart']}}
        self.provisioner.preflight()
        self.assertIsNone(self.provisioner.inventory_policy_id)
        self.manager.rows['policies'][7]['policy'] = manager_policy()
        self.provisioner.preflight()
        self.manager.rows['policies'][7]['policy']['actions'].append('agent:restart')
        with self.assertRaisesRegex(SetupError, 'policy changed'):
            self.provisioner.create()
        self.assertEqual(self.provisioner.created, [])
        self.assertFalse(any(call[0] != 'GET' for call in self.manager.calls))

    def test_wazuh_error_reports_endpoint_and_codes_without_remote_text(self):
        api = object.__new__(API)
        api.request = Mock(return_value={'error': 2, 'message': 'synthetic-private-password', 'data': {
            'affected_items': [], 'total_failed_items': 1, 'failed_items': [
                {'id': 'synthetic-private-password', 'error': {'code': 4009, 'message': 'synthetic-private-password'}}]}})
        with self.assertRaises(SetupError) as error:
            api.manager_items('POST', '/security/policies', json={'password': 'synthetic-private-password'})
        self.assertIn('POST /security/policies', str(error.exception))
        self.assertIn('4009', str(error.exception))
        self.assertNotIn('synthetic-private-password', str(error.exception))

    def test_creation_verifies_minimal_roles_and_bounded_reads(self):
        self.provisioner.preflight()
        self.provisioner.create()
        reader = Manager(self.plan)
        self.provisioner.verify_readers(reader, self.indexer)
        self.assertTrue(reader.logged_in)
        self.assertEqual(self.manager.rows['policies'][100]['policy'], manager_policy())
        self.assertEqual(self.manager.rows['users'][102]['roles'], [101])
        self.assertFalse(self.manager.rows['users'][102]['allow_run_as'])
        path = '/_plugins/_security/api/roles/' + self.plan['indexer_role']
        self.assertEqual(self.indexer.rows[path], indexer_role('wazuh-alerts-4.x-*'))
        search = [call for call in self.indexer.calls if call[1].endswith('/_search')][0]
        self.assertEqual(search[2]['json']['size'], 1)
        self.assertFalse(search[2]['json']['_source'])

    def test_extra_global_role_is_rejected_and_cleanup_targets_only_new_resources(self):
        self.provisioner.preflight()
        self.provisioner.create()
        self.indexer.extra_roles = ['own_index']
        with self.assertRaisesRegex(SetupError, 'own_index'):
            self.provisioner.verify_readers(Manager(self.plan), self.indexer)
        self.assertEqual(self.provisioner.cleanup(), [])
        self.assertEqual(self.indexer.rows, {})
        self.assertTrue(all(not rows for rows in self.manager.rows.values()))
        deletes = [call for call in self.manager.calls if call[0] == 'DELETE']
        self.assertEqual([call[2]['params'] for call in deletes], [{'user_ids': 102}, {'role_ids': 101}, {'policy_ids': 100}])
        self.assertFalse(any('all' in str(call[2]) for call in deletes))

    def test_uncertain_creation_can_be_cleaned_up_by_exact_unique_name(self):
        self.provisioner.create()
        self.provisioner.created[0]['id'] = None
        self.assertEqual(self.provisioner.cleanup(), [])
        lookup = [call for call in self.manager.calls if call[0] == 'GET' and call[2].get('params', {}).get('q')]
        self.assertEqual(lookup[-1][2]['params']['q'], 'name=' + self.plan['manager_policy'])

    def test_permission_check_rejects_rbac_mode_change_and_names_are_unique(self):
        self.manager.mode = 'black'
        with self.assertRaises(SetupError): self.provisioner.verify_readers(Manager(self.plan), self.indexer)
        second = new_plan('afa', self.plan['index_pattern'])
        self.assertNotEqual(self.plan['manager_user'], second['manager_user'])
        self.assertLessEqual(len(self.plan['manager_role']), 64)
        self.assertNotEqual(self.plan['manager_password'], self.plan['indexer_password'])

    def test_http_failure_never_exposes_remote_body_or_credentials(self):
        api = object.__new__(API)
        api.label, api.url, api.verify = 'Indexer', 'https://localhost:19200', 'public.pem'
        api.session = Mock()
        api.session.request.return_value = Mock(status_code=403, text='private administrator password')
        with self.assertRaises(SetupError) as error:
            api.request('PUT', '/_plugins/_security/api/roles/new', json={'password': 'synthetic-reader-secret'})
        self.assertNotIn('password', str(error.exception))
        self.assertIn('403', str(error.exception))
        self.assertIn('PUT Indexer role', str(error.exception))

    def test_bad_request_reports_safe_operation_without_claiming_permission_failure(self):
        api = object.__new__(API)
        api.label, api.url, api.verify = 'Indexer', 'https://localhost:19200', 'public.pem'
        api.session = Mock()
        api.session.request.return_value = Mock(status_code=400, text='private administrator password')
        with self.assertRaises(SetupError) as error:
            api.request('PATCH', OwnIndexExclusion.path, json=[{'op': 'test', 'value': 'synthetic-secret'}])
        message = str(error.exception)
        self.assertIn('PATCH own_index role mapping: HTTP 400', message)
        self.assertIn('request format', message)
        self.assertNotIn('permissions', message)
        self.assertNotIn('private', message)
        self.assertNotIn('synthetic-secret', message)

    def test_transport_probe_accepts_authentication_challenge_without_sending_credentials(self):
        api = object.__new__(API)
        api.label, api.url, api.verify = 'Manager', 'https://localhost:15500', 'public.pem'
        api.session = Mock()
        api.session.head.return_value.status_code = 401
        api.verify_transport()
        api.session.head.assert_called_once_with('https://localhost:15500/', timeout=(5, 10),
            verify='public.pem', allow_redirects=False)

    def test_network_and_tls_failures_have_distinct_sanitized_messages(self):
        api = object.__new__(API)
        api.label, api.url, api.verify = 'Manager', 'https://localhost:15500', 'public.pem'
        api.session = Mock()
        for error, message in [(requests.exceptions.SSLError('private detail'), 'certificate verification failed'),
                (requests.exceptions.Timeout('private detail'), 'timed out'),
                (requests.exceptions.ConnectionError('private detail'), 'unreachable')]:
            api.session.head.side_effect = error
            with self.assertRaisesRegex(SetupError, message) as caught:
                api.verify_transport()
            self.assertNotIn('private detail', str(caught.exception))
            api.session.request.side_effect = error
            with self.assertRaisesRegex(SetupError, message):
                api.request('POST', '/security/user/authenticate')


class OwnIndexExclusionTests(SimpleTestCase):
    def setUp(self):
        self.plan = new_plan('afa', 'wazuh-alerts-4.x-*')
        self.plan['exclude_own_index'] = True
        self.manager, self.indexer = Manager(self.plan), Indexer(self.plan)
        self.indexer.extra_roles = ['own_index']
        self.original = {'users': ['*'], 'backend_roles': [], 'and_backend_roles': [], 'hosts': [],
            'reserved': False, 'description': 'Existing global mapping'}
        self.indexer.rows[OwnIndexExclusion.path] = copy.deepcopy(self.original)
        self.provisioner = Provisioner(self.manager, self.indexer, self.plan)

    def test_pattern_excludes_only_the_exact_new_service_identity(self):
        username = self.plan['indexer_user']
        pattern = exclusion_users(username)[0][1:-1].replace(r'\z', r'\Z')
        self.assertIsNone(re.fullmatch(pattern, username))
        for other in ['admin', 'kibanaserver', 'analyst', '', 'unicode-\u03b1', username + '2',
                username.upper(), username + '\n', 'prefix_' + username, 'line\nname']:
            self.assertIsNotNone(re.fullmatch(pattern, other))
        with self.assertRaises(SetupError): exclusion_users('existing-admin')

    def test_explicit_exclusion_removes_extra_role_and_cleanup_restores_original_mapping(self):
        self.provisioner.preflight()
        self.assertTrue(all(call[0] == 'GET' for call in self.indexer.calls))
        self.provisioner.create()
        self.provisioner.verify_readers(Manager(self.plan), self.indexer)
        mapping = self.indexer.rows[OwnIndexExclusion.path]
        self.assertEqual(mapping['users'], exclusion_users(self.plan['indexer_user']))
        self.assertEqual(mapping['description'], self.original['description'])
        patch = next(call for call in self.indexer.calls if call[0] == 'PATCH')
        self.assertEqual(patch[2]['json'], [{'op': 'replace', 'path': '/users',
            'value': exclusion_users(self.plan['indexer_user'])}])
        self.assertEqual(self.provisioner.cleanup(), [])
        self.assertEqual(self.indexer.rows, {OwnIndexExclusion.path: self.original})
        patches = [call[2]['json'] for call in self.indexer.calls if call[0] == 'PATCH']
        self.assertEqual(patches[-1], [{'op': 'replace', 'path': '/users', 'value': ['*']}])

    def test_opensearch_rejects_json_patch_test_before_any_mutation(self):
        with self.assertRaisesRegex(SetupError, 'HTTP 400'):
            self.indexer.request('PATCH', OwnIndexExclusion.path,
                json=[{'op': 'test', 'path': '/users', 'value': ['*']},
                    {'op': 'replace', 'path': '/users', 'value': ['unexpected']}])
        self.assertEqual(self.indexer.rows[OwnIndexExclusion.path], self.original)

    def test_mapping_change_after_preflight_stops_before_patch(self):
        self.provisioner.preflight()
        self.indexer.rows[OwnIndexExclusion.path]['users'] = ['administrator-edited']
        with self.assertRaisesRegex(SetupError, 'mapping changed'):
            self.provisioner.create()
        self.assertFalse(any(call[0] == 'PATCH' for call in self.indexer.calls))
        self.assertEqual(self.provisioner.cleanup(), [])
        self.assertEqual(self.indexer.rows[OwnIndexExclusion.path]['users'], ['administrator-edited'])

    def test_custom_or_reserved_mappings_are_rejected_before_account_creation(self):
        for field, value in [('users', ['admin']), ('reserved', True), ('backend_roles', ['*']),
                ('and_backend_roles', ['staff']), ('hosts', ['*'])]:
            self.indexer.rows[OwnIndexExclusion.path] = {**self.original, field: value}
            with self.assertRaises(SetupError): self.provisioner.preflight()
            self.assertEqual(self.provisioner.created, [])
        self.assertTrue(all(call[0] == 'GET' for call in self.indexer.calls))

    def test_uncertain_patch_reply_can_restore_only_its_own_change(self):
        self.provisioner.preflight()
        original_request = self.indexer.request
        def request(method, path, **kwargs):
            result = original_request(method, path, **kwargs)
            if method == 'PATCH': raise SetupError('Lost reply')
            return result
        with patch.object(self.indexer, 'request', side_effect=request):
            with self.assertRaises(SetupError): self.provisioner.create()
        self.assertEqual(self.provisioner.cleanup(), [])
        self.assertEqual(self.indexer.rows[OwnIndexExclusion.path], self.original)

    def test_failed_user_deletion_keeps_the_exclusion_and_reports_mapping_for_review(self):
        self.provisioner.preflight()
        self.provisioner.create()
        original_request = self.indexer.request
        def request(method, path, **kwargs):
            if method == 'DELETE' and '/internalusers/' in path:
                raise SetupError('Deletion unavailable')
            return original_request(method, path, **kwargs)
        with patch.object(self.indexer, 'request', side_effect=request):
            failures = self.provisioner.cleanup()
        self.assertTrue(any(item['kind'] == 'rolesmapping' for item in failures))
        self.assertEqual(self.indexer.rows[OwnIndexExclusion.path]['users'], exclusion_users(self.plan['indexer_user']))

    def test_cleanup_preserves_external_mapping_edits(self):
        self.provisioner.preflight()
        self.provisioner.create()
        self.indexer.rows[OwnIndexExclusion.path]['users'] = ['administrator-edited']
        failures = self.provisioner.cleanup()
        self.assertTrue(any(item['kind'] == 'rolesmapping' for item in failures))
        self.assertEqual(self.indexer.rows[OwnIndexExclusion.path]['users'], ['administrator-edited'])


class BootstrapExchangeTests(SimpleTestCase):
    def test_existing_sudo_docker_access_does_not_require_root_python(self):
        with patch('SL_SIEM.bootstrap_remote.shutil.which', return_value='/test/sudo'), \
                patch('SL_SIEM.bootstrap_remote.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 1, b''),
                    subprocess.CompletedProcess([], 0, b'["API_USERNAME=test"]')]) as run:
            self.assertEqual(inspect_environment('manager'), b'["API_USERNAME=test"]')
        self.assertEqual(run.call_args_list[1].args[0],
            ['sudo', '-n', 'docker', 'inspect', '--format', '{{json .Config.Env}}', 'manager'])
        self.assertEqual(run.call_count, 2)

    def test_interactive_fallback_elevates_only_docker(self):
        with patch('SL_SIEM.bootstrap_remote.shutil.which', return_value='/test/sudo'), \
                patch('SL_SIEM.bootstrap_remote.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 1, b''), subprocess.CompletedProcess([], 1, b''),
                    subprocess.CompletedProcess([], 0, b'[]')]) as run:
            self.assertEqual(inspect_environment('manager'), b'[]')
        self.assertEqual(run.call_args.args[0][:5],
            ['sudo', '-p', '[sudo] password for %u: ', 'docker', 'inspect'])
        self.assertNotIn('stderr', run.call_args.kwargs)

    def test_remote_export_is_encrypted_and_bound_to_nonce_and_chunk_order(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        options = {'container': 'single-node-wazuh.manager-1', 'nonce': 'a1b2c3d4',
            'public_key': key.public_key().public_bytes(serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo).decode()}
        environment = ['API_USERNAME=administrator', 'API_PASSWORD=synthetic-private-manager-password',
            'INDEXER_USERNAME=search-administrator', 'INDEXER_PASSWORD=synthetic-private-search-password',
            'UNRELATED_SECRET=do-not-export']
        commands = []
        def run(command, **kwargs):
            commands.append(command)
            if command[0] == 'docker':
                self.assertEqual(command[1:4], ['inspect', '--format', '{{json .Config.Env}}'])
                return subprocess.CompletedProcess(command, 0, json.dumps(environment).encode())
            self.assertEqual(command[:4], ['openssl', 'pkeyutl', '-encrypt', '-pubin'])
            self.assertIn('rsa_padding_mode:oaep', command)
            self.assertIn('rsa_oaep_md:sha256', command)
            public = serialization.load_pem_public_key(Path(command[command.index('-inkey') + 1]).read_bytes())
            label = bytes.fromhex(next(value.split(':', 1)[1] for value in command if value.startswith('rsa_oaep_label:')))
            ciphertext = public.encrypt(kwargs['input'], padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                algorithm=hashes.SHA256(), label=label))
            return subprocess.CompletedProcess(command, 0, ciphertext)
        with patch('SL_SIEM.bootstrap_remote.shutil.which', return_value='/test/binary'), \
                patch('SL_SIEM.bootstrap_remote.subprocess.run', side_effect=run):
            envelope = collect(options)
        encoded = base64.b64encode(json.dumps(envelope).encode()).decode()
        output = 'SL_SIEM_BOOTSTRAP_BEGIN\n' + encoded + '\nSL_SIEM_BOOTSTRAP_END'
        decrypted = decrypt_bootstrap(output, key, options['nonce'])
        self.assertEqual(decrypted['manager_password'], 'synthetic-private-manager-password')
        self.assertNotIn('UNRELATED_SECRET', decrypted)
        self.assertNotIn('synthetic-private-manager-password', output)
        self.assertNotIn('synthetic-private-manager-password', str(commands))
        with self.assertRaises(SetupError): decrypt_bootstrap(output, key, 'incorrect-nonce')
        envelope['chunks'].reverse()
        tampered = 'SL_SIEM_BOOTSTRAP_BEGIN\n' + base64.b64encode(json.dumps(envelope).encode()).decode() + '\nSL_SIEM_BOOTSTRAP_END'
        with self.assertRaises(SetupError): decrypt_bootstrap(tampered, key, options['nonce'])


class SetupCommandTests(SimpleTestCase):
    def test_closed_network_stops_before_bootstrap_or_recovery_file_creation(self):
        tenant = SimpleNamespace(code='afa', name='AFA', is_active=True, status='active')
        connection = SimpleNamespace(tenant=tenant, name='Default', is_active=True, ca_certificate='public fixture',
            index_pattern='wazuh-alerts-4.x-*', manager_password_encrypted='', indexer_password_encrypted='')
        objects = Mock()
        objects.select_related.return_value.filter.return_value.filter.return_value.first.return_value = connection
        command = Command(stdout=StringIO(), stderr=StringIO())
        with tempfile.TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory) / 'backend'), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.WazuhConnection.objects', objects), \
                patch.object(command, 'check_network', side_effect=CommandError('Tunnel unavailable')), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.bootstrap_over_ssh') as bootstrap:
            with self.assertRaisesRegex(CommandError, 'Tunnel unavailable'):
                command.handle(tenant_code='afa', apply=True, dedicated=True, ssh_port=22)
            bootstrap.assert_not_called()
            self.assertFalse((Path(directory) / '.local').exists())

    def run_setup(self, directory, *, concurrent_change=False):
        tenant = SimpleNamespace(code='afa', name='AFA', is_active=True, status='active')
        connection = SimpleNamespace(pk='connection', tenant=tenant, name='Default', is_active=True, tenant_id=4,
            ca_certificate='public certificate fixture', index_pattern='wazuh-alerts-4.x-*',
            manager_url='https://localhost:15500', indexer_url='https://localhost:19200',
            manager_tls_server_name='localhost', indexer_tls_server_name='wazuh.indexer',
            manager_password_encrypted='', indexer_password_encrypted='',
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc), save=Mock())
        current = SimpleNamespace(**vars(connection))
        if concurrent_change:
            current.updated_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
        objects, provisioner = Mock(), Mock()
        objects.select_related.return_value.filter.return_value.filter.return_value.first.return_value = connection
        objects.select_for_update.return_value.get.return_value = current
        provisioner.cleanup.return_value = []
        output, errors = StringIO(), StringIO()
        command = Command(stdout=output, stderr=errors)
        with self.settings(BASE_DIR=Path(directory) / 'backend', SECRET_KEY='test-account-setup-key', DEBUG=True), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.WazuhConnection.objects', objects), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.bootstrap_over_ssh', return_value={
                    'manager_user': 'bootstrap-admin', 'manager_password': 'private-manager-bootstrap',
                    'indexer_user': 'bootstrap-admin', 'indexer_password': 'private-indexer-bootstrap'}), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.API'), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.Provisioner', return_value=provisioner), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.transaction.atomic', side_effect=lambda: nullcontext()), \
                patch('SL_SIEM.management.commands.setup_siem_wazuh.log_business_event') as audit:
            options = dict(tenant_code='afa', apply=True, dedicated=True, ssh='siem@example.test',
                ssh_port=22, manager_container='manager')
            if concurrent_change:
                with self.assertRaisesRegex(CommandError, 'settings changed'):
                    command.handle(**options)
                provisioner.cleanup.assert_called_once()
                current.save.assert_not_called()
                audit.assert_not_called()
            else:
                command.handle(**options)
                provisioner.cleanup.assert_not_called()
                current.save.assert_called_once()
                self.assertTrue(current.enabled and current.dedicated)
                self.assertEqual(current.last_test_status, 'success')
                for engine in ('manager', 'indexer'):
                    secret = decrypt_credential(getattr(current, engine + '_password_encrypted'), context=f'wazuh:4:{engine}')
                    self.assertNotIn('bootstrap', secret)
                    self.assertGreater(len(secret), 30)
            record = next((Path(directory) / '.local' / 'wazuh').glob('*.encrypted'))
            contents = record.read_text()
            plan = json.loads(decrypt_credential(contents, context='wazuh:4:account-setup'))
            self.assertNotIn(plan['manager_password'], contents + output.getvalue() + errors.getvalue() + str(audit.call_args))
            self.assertNotIn('private-manager-bootstrap', contents + output.getvalue() + errors.getvalue())
            self.assertNotIn('private-indexer-bootstrap', contents + output.getvalue() + errors.getvalue())

    def test_verified_readers_are_saved_encrypted_and_admin_secrets_are_not_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_setup(directory)

    def test_concurrent_local_change_rolls_back_new_remote_accounts(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_setup(directory, concurrent_change=True)
