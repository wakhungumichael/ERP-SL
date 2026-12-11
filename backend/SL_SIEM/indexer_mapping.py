"""Optional, reversible exclusion of one new service identity from own_index."""
import re

from .account_setup import SetupError


def exclusion_users(username):
    if not re.fullmatch(r'sl_siem_[a-z0-9_]+_idx', username):
        raise SetupError('Only a newly generated SIEM Indexer username can be excluded.')
    # OpenSearch WildcardMatcher uses Java Pattern.matches for /.../ patterns.
    # DOTALL preserves the original wildcard for every other possible username;
    # Java's \z makes the exclusion an exact whole-string match.
    return ['/(?s)(?!' + username + r'\z).*/']


class OwnIndexExclusion:
    path = '/_plugins/_security/api/rolesmapping/own_index'

    def __init__(self, indexer, username):
        self.indexer, self.username = indexer, username
        self.before = None
        self.after_users = exclusion_users(username)
        self.attempted = False

    def read(self):
        response = self.indexer.request('GET', self.path, allowed=(200, 404))
        if not isinstance(response, dict) or not isinstance(response.get('own_index'), dict):
            raise SetupError('The own_index mapping could not be reviewed. No automatic mapping change is supported for this configuration.')
        return response['own_index']

    def preflight(self):
        mapping = self.read()
        if (mapping.get('users') != ['*'] or mapping.get('reserved') is True
            or any(mapping.get(key) not in (None, []) for key in ('backend_roles', 'and_backend_roles', 'hosts'))):
            raise SetupError('Automatic own_index exclusion requires its unchanged default users=[*] mapping with no backend-role or host mappings. Ask the administrator to review this custom configuration.')
        # Keep a detached snapshot even when an API adapter reuses dictionaries.
        from copy import deepcopy
        self.before = deepcopy(mapping)

    def apply(self):
        if self.before is None or self.read() != self.before:
            raise SetupError('The own_index mapping changed during setup. No mapping update was made.')
        # Security REST API 2.19 accepts add/replace/remove, not JSON Patch test.
        # Read-before/write/read-after detects observed edits, but is not an
        # atomic compare-and-swap. Administrators must avoid concurrent edits.
        self.attempted = True  # Includes a lost reply after a successful PATCH.
        self.indexer.request('PATCH', self.path, json=[
            {'op': 'replace', 'path': '/users', 'value': self.after_users}])
        mapping = self.read()
        if mapping.get('users') != self.after_users or any(mapping.get(key) not in (None, [])
                for key in ('backend_roles', 'and_backend_roles', 'hosts')):
            raise SetupError('The service-account exclusion could not be verified. Setup will attempt cleanup.')

    def restore(self):
        if not self.attempted:
            return
        # Never restore wildcard privileges while the new account still exists.
        account = self.indexer.request('GET', '/_plugins/_security/api/internalusers/' + self.username, allowed=(200, 404))
        if account is not None:
            raise SetupError('The new Indexer user must be removed before restoring its own_index mapping.')
        current = self.read()
        if current.get('users') == ['*']:
            self.attempted = False
            return
        if current.get('users') != self.after_users:
            raise SetupError('The own_index mapping was edited elsewhere; automatic restoration was skipped.')
        self.indexer.request('PATCH', self.path, json=[
            {'op': 'replace', 'path': '/users', 'value': ['*']}])
        if self.read().get('users') != ['*']:
            raise SetupError('The original own_index users mapping could not be verified after restoration.')
        self.attempted = False
