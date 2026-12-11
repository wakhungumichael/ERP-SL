"""Add a separate read-only policy to the verified dedicated Manager role."""
import re
from .account_setup import SetupError, is_inventory_policy


def sca_policy():
    return {'actions': ['sca:read'], 'resources': ['agent:id:*', 'agent:group:*'], 'effect': 'allow'}


def is_sca_policy(value):
    expected = sca_policy()
    return (isinstance(value, dict) and set(value) == set(expected) and value['effect'] == 'allow'
        and all(isinstance(value.get(key), list) and all(isinstance(item, str) for item in value[key])
            and set(value[key]) == set(expected[key]) for key in ('actions', 'resources')))


class ScaReaderAccess:
    def __init__(self, admin, reader, connection):
        self.admin, self.reader, self.connection = admin, reader, connection
        self.role_id = self.policy_id = None
        self.created = self.linked = False

    def apply(self):
        config = self.admin.request('GET', '/security/config')
        if config.get('error', 0) or config.get('data', {}).get('rbac_mode') != 'white':
            raise SetupError('Manager must use allow-list RBAC. No global configuration was changed.')
        users = []
        for offset in range(0, 10000, 100):
            page = self.admin.manager_items('GET', '/security/users', params={'offset': offset, 'limit': 100})
            users.extend(page)
            if len(page) < 100:
                break
        else:
            raise SetupError('Manager user verification exceeded the safe setup limit.')
        owned = [row for row in users if row.get('username') == self.connection.manager_user]
        if len(owned) != 1 or owned[0].get('allow_run_as') is not False or len(owned[0].get('roles', [])) != 1:
            raise SetupError('The saved Manager account must be a dedicated SL SIEM reader with one role and no run-as access.')
        self.role_id = owned[0]['roles'][0]
        if [row.get('username') for row in users if self.role_id in row.get('roles', [])] != [self.connection.manager_user]:
            raise SetupError('The Manager role is shared. No role was changed.')
        role = self.admin.manager_items('GET', '/security/roles', params={'role_ids': self.role_id})
        if len(role) != 1 or not re.fullmatch(r'sl_siem_[a-z0-9_]+_inventory', role[0].get('name', '')) or role[0].get('rules', []):
            raise SetupError('The saved Manager role is not the expected independent inventory reader.')
        self.original = sorted(role[0].get('policies', []))
        policies = self.admin.manager_items('GET', '/security/policies', params={'policy_ids': ','.join(map(str, self.original))})
        if len(policies) != len(self.original) or not any(is_inventory_policy(p.get('policy')) for p in policies) or any(
                not is_inventory_policy(p.get('policy')) and not is_sca_policy(p.get('policy')) for p in policies):
            raise SetupError('The Manager role has unexpected policy permissions. Existing policies were preserved.')
        existing = [row for row in policies if is_sca_policy(row.get('policy'))]
        if existing:
            self.policy_id = existing[0]['id']
        else:
            name = role[0]['name']+'_sca'
            existing = self.admin.manager_items('GET', '/security/policies', params={'q': 'name='+name, 'limit': 2})
            if existing:
                if len(existing) != 1 or not is_sca_policy(existing[0].get('policy')):
                    raise SetupError('The proposed SCA policy name has a different scope. No policy was changed.')
                self.policy_id = existing[0]['id']
            else:
                rows = self.admin.manager_items('POST', '/security/policies', json={'name': name, 'policy': sca_policy()})
                if len(rows) != 1 or type(rows[0].get('id')) is not int:
                    raise SetupError('The new SCA policy could not be identified.')
                self.policy_id, self.created = rows[0]['id'], True
            current = self.admin.manager_items('GET', '/security/roles', params={'role_ids': self.role_id})
            if len(current) != 1 or sorted(current[0].get('policies', [])) != self.original:
                raise SetupError('The Manager role changed concurrently. Existing edits were preserved.')
            self.linked = True  # A timeout may occur after the Manager accepts this link.
            self.admin.manager_items('POST', f'/security/roles/{self.role_id}/policies', params={'policy_ids': self.policy_id})
        # A fresh token reflects the newly linked policy. No commands are sent.
        self.reader.login_manager()
        effective = self.reader.manager_items('GET', '/security/users/me')
        effective_roles = effective[0].get('roles', []) if len(effective) == 1 else []
        role_ids = [row.get('id') if isinstance(row, dict) else row for row in effective_roles]
        if (len(effective) != 1 or effective[0].get('id') != owned[0]['id']
                or effective[0].get('username') != self.connection.manager_user or role_ids != [self.role_id]):
            raise SetupError('The saved reader effective role could not be verified.')
        final = self.admin.manager_items('GET', '/security/roles', params={'role_ids': self.role_id})
        if len(final) != 1 or sorted(final[0].get('policies', [])) != sorted(set(self.original+[self.policy_id])):
            raise SetupError('The Manager role policy links changed during verification.')
        agents = self.reader.manager_items('GET', '/agents', params={'limit': 1, 'q': 'id!=000'})
        if not agents or not re.fullmatch(r'[0-9]{3,8}', str(agents[0].get('id', ''))):
            raise SetupError('Register an endpoint before verifying SCA source reads.')
        self.reader.manager_items('GET', '/sca/'+str(agents[0]['id']), params={'limit': 1})

    def restore(self):
        if self.linked:
            current = self.admin.manager_items('GET', '/security/roles', params={'role_ids': self.role_id})
            expected = sorted(set(self.original+[self.policy_id]))
            if len(current) != 1 or sorted(current[0].get('policies', [])) not in (self.original, expected):
                raise SetupError('Manager policy links changed concurrently. Review the dedicated role; concurrent changes were preserved.')
            if sorted(current[0].get('policies', [])) == expected:
                self.admin.manager_items('DELETE', f'/security/roles/{self.role_id}/policies', params={'policy_ids': self.policy_id})
            self.linked = False
        if self.created:
            self.admin.manager_items('DELETE', '/security/policies', params={'policy_ids': self.policy_id})
            self.created = False
