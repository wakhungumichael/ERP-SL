"""Provision new, scoped SIEM readers without changing existing identities."""
import base64
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import requests

from .tls import VerifiedTLSAdapter


class SetupError(Exception):
    """Public, sanitized setup error; never include a remote body or password."""


def decrypt_bootstrap(output, private_key, nonce):
    begin, end = 'SL_SIEM_BOOTSTRAP_BEGIN', 'SL_SIEM_BOOTSTRAP_END'
    try:
        if output.count(begin) != 1 or output.count(end) != 1:
            raise ValueError()
        encoded = ''.join(output.split(begin, 1)[1].split(end, 1)[0].split())
        envelope = json.loads(base64.b64decode(encoded, validate=True))
        chunks = envelope['chunks']
        if not isinstance(chunks, list) or not 1 <= len(chunks) <= 96:
            raise ValueError()
        cleartext = bytearray()
        for index, chunk in enumerate(chunks):
            label = (nonce + ':' + str(index) + ':' + str(len(chunks))).encode()
            cleartext.extend(private_key.decrypt(base64.b64decode(chunk, validate=True),
                padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=label)))
        data = json.loads(cleartext)
        if data.pop('nonce') != nonce or set(data) != {'manager_user', 'manager_password', 'indexer_user', 'indexer_password'}:
            raise ValueError()
        if not all(isinstance(value, str) and 0 < len(value) <= 4096 for value in data.values()):
            raise ValueError()
        return data
    except (ValueError, KeyError, TypeError):
        raise SetupError('The encrypted SSH bootstrap exchange could not be verified.') from None


def bootstrap_over_ssh(target, port, container):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*', target):
        raise SetupError('Use the SSH address in user@hostname form.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', container):
        raise SetupError('Use the exact Manager container name or ID.')
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    nonce = secrets.token_hex(16)
    options = {'container': container, 'nonce': nonce,
        'public_key': private_key.public_key().public_bytes(serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo).decode()}
    source = 'OPTIONS = ' + repr(options) + '\n' + Path(__file__).with_name('bootstrap_remote.py').read_text()
    encoded = base64.b64encode(source.encode()).decode()
    remote = "python3 -c \"import base64;exec(base64.b64decode('" + encoded + "'))\""
    command = ['ssh', '-tt', '-o', 'StrictHostKeyChecking=yes', '-o', 'ForwardAgent=no',
        '-o', 'ConnectTimeout=10', '-p', str(port), target, remote]
    print('Using existing Docker access, or sudo docker if needed. Enter SSH/sudo passwords only at terminal prompts. Administrator API passwords will not be displayed.', flush=True)
    process = subprocess.Popen(command, stdout=subprocess.PIPE)
    captured, pending = bytearray(), b''
    hidden = False
    try:
        while True:
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            captured.extend(chunk)
            if len(captured) > 131072:
                raise SetupError('SSH bootstrap output exceeded its limit.')
            # Display prompts immediately and suppress the encrypted envelope.
            pending += chunk
            while pending:
                marker = ('SL_SIEM_BOOTSTRAP_END' if hidden else 'SL_SIEM_BOOTSTRAP_BEGIN').encode()
                position = pending.find(marker)
                if position >= 0:
                    if not hidden:
                        sys.stdout.buffer.write(pending[:position])
                    pending = pending[position + len(marker):]
                    hidden = not hidden
                    continue
                keep = next((length for length in range(min(len(marker) - 1, len(pending)), 0, -1)
                    if pending.endswith(marker[:length])), 0)
                if not hidden:
                    sys.stdout.buffer.write(pending[:-keep] if keep else pending)
                pending = pending[-keep:] if keep else b''
                break
            sys.stdout.buffer.flush()
        if process.wait() != 0:
            raise SetupError('SSH bootstrap lookup failed. Check the terminal message; no API password is needed in chat.')
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait()
        process.stdout.close()
    return decrypt_bootstrap(captured.decode('utf-8', errors='replace'), private_key, nonce)


def new_plan(tenant_code, index_pattern, vulnerability_index_pattern=None):
    safe_code = re.sub(r'[^a-z0-9_]', '_', tenant_code.lower())[:16]
    prefix = 'sl_siem_' + safe_code + '_' + secrets.token_hex(8)
    return {'manager_user': prefix + '_mgr', 'manager_role': prefix + '_inventory',
        'manager_policy': prefix + '_agents', 'indexer_user': prefix + '_idx',
        'indexer_role': prefix + '_alerts', 'index_pattern': index_pattern, 'vulnerability_index_pattern': vulnerability_index_pattern,
        'manager_password': secrets.token_urlsafe(30) + 'Aa1!',
        'indexer_password': secrets.token_urlsafe(30) + 'Aa1!'}


def manager_policy():
    return {'actions': ['agent:read'], 'resources': ['agent:id:*', 'agent:group:*'], 'effect': 'allow'}


def is_inventory_policy(policy):
    expected = manager_policy()
    return (isinstance(policy, dict) and set(policy) == set(expected) and policy.get('effect') == 'allow'
        and all(isinstance(policy.get(key), list) and all(isinstance(item, str) for item in policy[key])
            and set(policy[key]) == set(expected[key]) for key in ('actions', 'resources')))


def manager_failure(method, path, data):
    # Numeric codes and a fixed endpoint are useful without printing response
    # messages, failed item IDs, request bodies or credential values.
    codes = set()
    top = data.get('error')
    if type(top) is int and top:
        codes.add(top)
    payload = data.get('data', {})
    if isinstance(payload, dict):
        failures = payload.get('failed_items', [])
        if isinstance(failures, list):
            for item in failures[:20]:
                if isinstance(item, dict) and isinstance(item.get('error'), dict):
                    code = item['error'].get('code')
                    if type(code) is int:
                        codes.add(code)
    endpoint = path if re.fullmatch(r'/security/(users|roles|policies)(/[0-9]+/(roles|policies))?', path) else '/agents'
    operation = method if method in ('GET', 'POST', 'DELETE') else 'request'
    suffix = '; Wazuh codes ' + ', '.join(str(code) for code in sorted(codes)) if codes else ''
    return 'Manager rejected ' + operation + ' ' + endpoint + suffix + '.'


def indexer_role(index_pattern, vulnerability_index_pattern=None):
    patterns = [index_pattern]
    if vulnerability_index_pattern is not None:
        if not re.fullmatch(r'wazuh-states-vulnerabilities-[a-z0-9._*-]{1,120}', vulnerability_index_pattern):
            raise SetupError('Choose a restricted Wazuh vulnerability state index.')
        patterns.append(vulnerability_index_pattern)
    return {'cluster_permissions': [], 'index_permissions': [
        {'index_patterns': patterns, 'allowed_actions': ['read']}], 'tenant_permissions': []}


def http_failure(label, method, path, status):
    # Fixed labels only: never echo a URL, generated identity, query or body.
    resource = 'API request'
    if path == '/_plugins/_security/api/rolesmapping/own_index':
        resource = 'own_index role mapping'
    elif re.fullmatch(r'/_plugins/_security/api/(roles|internalusers)/[A-Za-z0-9_]+', path):
        resource = 'Indexer role' if '/roles/' in path else 'Indexer user'
    operation = method if method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE') else 'request'
    hint = {
        400: 'The API rejected the request format or values; check compatibility with the installed version.',
        401: 'API authentication failed; check the configured administrator credentials.',
        403: 'The API denied access; check the configured administrator permissions.',
        404: 'The API resource was not found; check the configured API route and version.',
        409: 'A concurrent configuration change was reported; review before retrying.',
    }.get(status, 'Check API service availability and compatibility.')
    return f'{label}: {operation} {resource}: HTTP {status}. {hint}'


class API:
    def __init__(self, label, url, tls_name, trust_bundle, credentials=None):
        self.label, self.url = label, url.rstrip('/')
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.mount(self.url + '/', VerifiedTLSAdapter(trust_bundle=str(trust_bundle), server_name=tls_name))
        self.session.auth = credentials
        self.verify = str(trust_bundle)

    def close(self):
        self.session.close()

    def verify_transport(self):
        """Check reachability and TLS without sending an API credential."""
        try:
            response = self.session.head(self.url + '/', timeout=(5, 10), verify=self.verify,
                allow_redirects=False)
            if 300 <= response.status_code < 400 or response.status_code >= 500:
                raise SetupError(self.label + ': API returned HTTP ' + str(response.status_code) + '. Check the API route and service availability.')
        except requests.exceptions.SSLError:
            raise SetupError(self.label + ': HTTPS certificate verification failed. Check the saved trusted certificates and TLS hostname.') from None
        except requests.exceptions.Timeout:
            raise SetupError(self.label + ': API timed out. Check the SSH tunnel or configured network route.') from None
        except requests.RequestException:
            raise SetupError(self.label + ': API is unreachable. Start or reconnect the SSH tunnel and keep its terminal open, or check the configured API route.') from None

    def request(self, method, path, *, allowed=(200, 201), **kwargs):
        try:
            response = self.session.request(method, self.url + path, timeout=(5, 20), verify=self.verify,
                allow_redirects=False, **kwargs)
            if response.status_code not in allowed:
                raise SetupError(http_failure(self.label, method, path, response.status_code))
            if response.status_code == 404:
                return None
            if len(response.content) > 2097152:
                raise SetupError(self.label + ': response exceeded the setup limit.')
            return response.json()
        except requests.exceptions.SSLError:
            raise SetupError(self.label + ': HTTPS certificate verification failed. Check the trusted certificates and TLS hostname.') from None
        except requests.exceptions.Timeout:
            raise SetupError(self.label + ': API timed out. Check the SSH tunnel or configured network route.') from None
        except requests.RequestException:
            raise SetupError(self.label + ': API is unreachable. Check that the SSH tunnel is still running or that the configured API route is available.') from None
        except ValueError:
            raise SetupError(self.label + ': invalid setup response.') from None

    def login_manager(self):
        data = self.request('POST', '/security/user/authenticate', params={'raw': 'false'})
        token = data.get('data', {}).get('token')
        if not isinstance(token, str) or not token or len(token) > 16384:
            raise SetupError('Manager authentication returned an invalid token.')
        self.session.auth = None
        self.session.headers['Authorization'] = 'Bearer ' + token

    def manager_items(self, method, path, **kwargs):
        data = self.request(method, path, **kwargs)
        if data.get('error', 0) or data.get('data', {}).get('total_failed_items', 0):
            raise SetupError(manager_failure(method, path, data))
        items = data.get('data', {}).get('affected_items')
        if not isinstance(items, list):
            raise SetupError('Manager returned an invalid account setup result.')
        return items


class Provisioner:
    """All mutations affect only newly generated names; cleanup never uses 'all'."""
    def __init__(self, manager, indexer, plan):
        self.manager, self.indexer, self.plan = manager, indexer, plan
        self.created = []
        self.inventory_policy_id = None
        self.own_index_exclusion = None
        if plan.get('exclude_own_index') is True:
            from .indexer_mapping import OwnIndexExclusion
            self.own_index_exclusion = OwnIndexExclusion(indexer, plan['indexer_user'])

    def preflight(self):
        self.inventory_policy_id = None
        config = self.manager.request('GET', '/security/config')
        if config.get('error', 0) or config.get('data', {}).get('rbac_mode') != 'white':
            raise SetupError('Manager must use allow-list RBAC (white mode) for this read-only setup. No global configuration was changed.')
        for kind, key in [('users', 'manager_user'), ('roles', 'manager_role'), ('policies', 'manager_policy')]:
            field = 'username' if kind == 'users' else 'name'
            if self.manager.manager_items('GET', '/security/' + kind,
                params={'q': field + '=' + self.plan[key], 'limit': 1}):
                raise SetupError('A proposed Manager identity already exists. Existing identities will not be overwritten.')
        for kind, key in [('roles', 'indexer_role'), ('internalusers', 'indexer_user')]:
            if self.indexer.request('GET', '/_plugins/_security/api/' + kind + '/' + self.plan[key], allowed=(200, 404)) is not None:
                raise SetupError('A proposed Indexer identity already exists. Existing identities will not be overwritten.')
        if self.own_index_exclusion:
            self.own_index_exclusion.preflight()
        # Wazuh enforces uniqueness of policy bodies as well as names. Its
        # built-in agents_read_agents normally already has this exact policy.
        # Read bounded pages so a renamed equivalent policy also works.
        for offset in range(0, 5000, 100):
            policies = self.manager.manager_items('GET', '/security/policies', params={'limit': 100, 'offset': offset})
            for row in policies:
                if is_inventory_policy(row.get('policy')) and type(row.get('id')) is int and row['id'] > 0:
                    self.inventory_policy_id = row['id']
                    return
            if len(policies) < 100:
                return
        raise SetupError('Manager policy inventory exceeded the setup limit. No identities were created.')

    def create_manager(self, kind, name, body):
        owned = {'engine': 'manager', 'kind': kind, 'name': name, 'id': None}
        self.created.append(owned)
        items = self.manager.manager_items('POST', '/security/' + kind, json=body)
        field = 'username' if kind == 'users' else 'name'
        if len(items) != 1 or items[0].get(field) != name or not isinstance(items[0].get('id'), int) or items[0]['id'] <= 0:
            raise SetupError('Manager could not confirm the new identity. Consult the encrypted recovery record.')
        owned['id'] = items[0]['id']
        return owned['id']

    def create_indexer(self, kind, name, body):
        self.created.append({'engine': 'indexer', 'kind': kind, 'name': name})
        self.indexer.request('PUT', '/_plugins/_security/api/' + kind + '/' + name, json=body)

    def create(self):
        p = self.plan
        policy_id = self.inventory_policy_id
        if policy_id is None:
            policy_id = self.create_manager('policies', p['manager_policy'], {'name': p['manager_policy'], 'policy': manager_policy()})
        else:
            existing = self.manager.manager_items('GET', '/security/policies', params={'policy_ids': policy_id})
            if len(existing) != 1 or existing[0].get('id') != policy_id or not is_inventory_policy(existing[0].get('policy')):
                raise SetupError('The existing inventory policy changed during setup. No existing policy was modified.')
        role_id = self.create_manager('roles', p['manager_role'], {'name': p['manager_role']})
        self.manager.manager_items('POST', '/security/roles/' + str(role_id) + '/policies', params={'policy_ids': policy_id})
        user_id = self.create_manager('users', p['manager_user'], {'username': p['manager_user'], 'password': p['manager_password']})
        self.manager.manager_items('POST', '/security/users/' + str(user_id) + '/roles', params={'role_ids': role_id})
        self.create_indexer('roles', p['indexer_role'], indexer_role(p['index_pattern'], p.get('vulnerability_index_pattern')))
        if self.own_index_exclusion:
            self.own_index_exclusion.apply()
        self.create_indexer('internalusers', p['indexer_user'], {'password': p['indexer_password'],
            'backend_roles': [], 'opendistro_security_roles': [p['indexer_role']],
            'attributes': {'purpose': 'SL SIEM alert reader'}})
        users = self.manager.manager_items('GET', '/security/users', params={'user_ids': user_id})
        roles = self.manager.manager_items('GET', '/security/roles', params={'role_ids': role_id})
        policies = self.manager.manager_items('GET', '/security/policies', params={'policy_ids': policy_id})
        if (len(users) != 1 or users[0].get('roles') != [role_id] or users[0].get('allow_run_as') is not False
            or len(roles) != 1 or roles[0].get('policies') != [policy_id]
            or len(policies) != 1 or policies[0].get('id') != policy_id or not is_inventory_policy(policies[0].get('policy'))):
            raise SetupError('Manager read-only permissions could not be verified.')
        actual = self.indexer.request('GET', '/_plugins/_security/api/roles/' + p['indexer_role']).get(p['indexer_role'], {})
        expected = indexer_role(p['index_pattern'], p.get('vulnerability_index_pattern'))
        permissions = actual.get('index_permissions', [])
        required = expected['index_permissions'][0]
        if (actual.get('cluster_permissions') != [] or actual.get('tenant_permissions') != []
            or len(permissions) != 1 or any(permissions[0].get(key) != value for key, value in required.items())
            or any(value not in (None, '', []) for key, value in permissions[0].items() if key not in required)):
            raise SetupError('Indexer read-only role could not be verified.')

    def verify_readers(self, manager_reader, indexer_reader):
        config = self.manager.request('GET', '/security/config')
        if config.get('error', 0) or config.get('data', {}).get('rbac_mode') != 'white':
            raise SetupError('Manager RBAC mode changed during setup; read-only access could not be verified.')
        manager_reader.login_manager()
        manager_reader.manager_items('GET', '/agents', params={'limit': 1})
        info = indexer_reader.request('GET', '/_plugins/_security/api/account')
        extras = set(info.get('roles', [])) - {self.plan['indexer_role']}
        if set(info.get('roles', [])) != {self.plan['indexer_role']} or info.get('backend_roles', []):
            names = ', '.join(sorted(str(role)[:80] for role in extras))
            raise SetupError('Indexer global mappings add unexpected privileges' + (': ' + names if names else '')
                + '. Review those mappings for the new service account. For the default own_index wildcard mapping, preview --exclude-own-index to exclude only the new reader.')
        result = indexer_reader.request('POST', '/' + self.plan['index_pattern'] + '/_search',
            json={'size': 1, '_source': False, 'query': {'match_all': {}}})
        if not isinstance(result.get('hits', {}).get('hits'), list):
            raise SetupError('Indexer alert search could not be verified.')
        if self.plan.get('vulnerability_index_pattern'):
            result = indexer_reader.request('POST', '/' + self.plan['vulnerability_index_pattern'] + '/_search',
                params={'allow_no_indices': 'false', 'allow_partial_search_results': 'false'},
                json={'size': 1, '_source': False, 'query': {'match_all': {}}})
            if not isinstance(result.get('hits', {}).get('hits'), list):
                raise SetupError('Indexer vulnerability state read access could not be verified.')

    def cleanup(self):
        failed = []
        for item in reversed(self.created):
            try:
                if item['engine'] == 'indexer':
                    self.indexer.request('DELETE', '/_plugins/_security/api/' + item['kind'] + '/' + item['name'], allowed=(200, 404))
                else:
                    identity_id = item['id']
                    if identity_id is None:
                        field = 'username' if item['kind'] == 'users' else 'name'
                        found = self.manager.manager_items('GET', '/security/' + item['kind'],
                            params={'q': field + '=' + item['name'], 'limit': 2})
                        found = [row for row in found if row.get(field) == item['name']]
                        if not found:
                            continue
                        if len(found) != 1 or not isinstance(found[0].get('id'), int) or found[0]['id'] <= 0:
                            raise SetupError('Could not identify a newly created resource for cleanup.')
                        identity_id = found[0]['id']
                    key = {'policies': 'policy_ids', 'roles': 'role_ids', 'users': 'user_ids'}[item['kind']]
                    self.manager.manager_items('DELETE', '/security/' + item['kind'], params={key: identity_id})
            except Exception:
                failed.append({key: value for key, value in item.items() if key != 'password'})
        if self.own_index_exclusion:
            try:
                self.own_index_exclusion.restore()
            except Exception:
                failed.append({'engine': 'indexer', 'kind': 'rolesmapping', 'name': 'own_index',
                    'note': 'Review the encrypted recovery record; automatic restoration was not confirmed.'})
        return failed
