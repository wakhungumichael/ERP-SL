"""Backend-only provider boundary. Live clients are opt-in and read-only.

The initial live client requires an explicitly dedicated Wazuh environment per
tenant. Shared-manager/index deployments need separate RBAC/namespace acceptance
before being supported. It does not import live records into the simulation.
"""
import fnmatch
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.core.exceptions import ImproperlyConfigured
from Platform_Core.credentials import decrypt_credential

from .models import SecurityEvent
from .tls import VerifiedTLSAdapter, validate_tls_server_name


class SnapshotTooLarge(ValueError):
    pass


VULNERABILITY_MAX_FINDINGS = 20000
VULNERABILITY_PAGE_SIZE = 500
VULNERABILITY_MAX_BYTES = 32 * 1024 * 1024
VULNERABILITY_MAX_SECONDS = 120


class SimulationProvider:
    @staticmethod
    def events(tenant):
        return SecurityEvent.objects.filter(tenant=tenant, is_synthetic=True)


class WazuhProvider:
    def __init__(self, tenant, connection=None):
        self._ca_path = None
        if connection is not None:
            if connection.tenant_id != tenant.pk:
                raise ImproperlyConfigured("The connection belongs to a different organization.")
            config = {"enabled": connection.enabled, "dedicated": connection.dedicated, "tenant_id": connection.tenant_id,
                "manager_url": connection.manager_url, "indexer_url": connection.indexer_url, "index_pattern": connection.index_pattern,
                "manager_tls_server_name": connection.manager_tls_server_name, "indexer_tls_server_name": connection.indexer_tls_server_name}
        else:
            try:
                connections = json.loads(os.getenv("SIEM_WAZUH_CONNECTIONS", "{}"))
                config = connections.get(tenant.code, {})
            except (ValueError, AttributeError):
                raise ImproperlyConfigured("Invalid SIEM_WAZUH_CONNECTIONS configuration.") from None
        if not isinstance(config, dict) or config.get("enabled") is not True:
            raise ImproperlyConfigured("Live Wazuh access is disabled for this organization.")
        if config.get("dedicated") is not True or str(config.get("tenant_id")) != str(tenant.pk):
            raise ImproperlyConfigured("This draft requires an approved dedicated Wazuh environment bound to the exact tenant ID.")
        self.tenant_id = tenant.pk
        self.manager_url = self._url(config.get("manager_url", ""))
        self.indexer_url = self._url(config.get("indexer_url", ""))
        try:
            self.tls_server_names = {engine: validate_tls_server_name(getattr(self, engine + "_url"),
                config.get(engine + "_tls_server_name", "")) for engine in ("manager", "indexer")}
        except ValueError as error:
            raise ImproperlyConfigured(str(error)) from None
        self.index_pattern = config.get("index_pattern", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._*-]{0,150}", self.index_pattern) or self.index_pattern in {"*", "_all"}:
            raise ImproperlyConfigured("Configure a restricted Wazuh alert index pattern.")
        if connection is not None:
            if not connection.manager_password_encrypted or not connection.indexer_password_encrypted:
                raise ImproperlyConfigured("Enter both service-account passwords before testing the connection.")
            self.manager_auth = (connection.manager_user, decrypt_credential(connection.manager_password_encrypted, context=f"wazuh:{tenant.pk}:manager"))
            self.indexer_auth = (connection.indexer_user, decrypt_credential(connection.indexer_password_encrypted, context=f"wazuh:{tenant.pk}:indexer"))
        else:
            self.manager_auth = (self._secret(config, "manager_user_env"), self._secret(config, "manager_password_env"))
            self.indexer_auth = (self._secret(config, "indexer_user_env"), self._secret(config, "indexer_password_env"))
        self.verify = config.get("ca_bundle") or True
        if not isinstance(self.verify, (bool, str)) or self.verify is not True and not isinstance(self.verify, str):
            raise ImproperlyConfigured("TLS certificate verification cannot be disabled.")
        self.session = requests.Session()
        self.session.trust_env = False
        if connection is not None and connection.ca_certificate:
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", suffix=".pem", delete=False) as certificate:
                certificate.write(connection.ca_certificate)
                self._ca_path = certificate.name
                self.verify = certificate.name
        try:
            for engine in ("manager", "indexer"):
                if self.tls_server_names[engine] or isinstance(self.verify, str):
                    self.session.mount(getattr(self, engine + "_url") + "/", VerifiedTLSAdapter(
                        trust_bundle=self.verify if isinstance(self.verify, str) else None,
                        server_name=self.tls_server_names[engine]))
        except (OSError, ValueError):
            self.close()
            raise ImproperlyConfigured("The trusted certificate bundle could not be loaded.") from None

    def close(self):
        self.session.close()
        if self._ca_path:
            Path(self._ca_path).unlink(missing_ok=True)
            self._ca_path = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @staticmethod
    def _url(value):
        if not isinstance(value, str):
            raise ImproperlyConfigured("Wazuh URLs must use HTTPS without embedded credentials.")
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ImproperlyConfigured("Wazuh URLs must use HTTPS without embedded credentials.")
        return value.rstrip("/")

    @staticmethod
    def _secret(config, key):
        variable = config.get(key)
        if not isinstance(variable, str) or not re.fullmatch(r"SIEM_[A-Z0-9_]+", variable):
            raise ImproperlyConfigured("Wazuh credential references must name SIEM_ environment variables.")
        value = os.getenv(variable)
        if not value:
            raise ImproperlyConfigured("A required Wazuh credential variable is not configured.")
        return value

    def _request(self, method, url, **kwargs):
        response = self.session.request(method, url, timeout=(5, 20), verify=self.verify,
            allow_redirects=False, **kwargs)
        if 300 <= response.status_code < 400:
            raise requests.RequestException("Wazuh redirected a request; redirects are disabled.")
        response.raise_for_status()
        return response

    def agents(self, *, offset=0, limit=100):
        if not 1 <= limit <= 500 or not 0 <= offset <= 100000:
            raise ValueError("Invalid bounded agent pagination.")
        token = self._request("POST", self.manager_url + "/security/user/authenticate",
            auth=self.manager_auth, params={"raw": "true"}).text.strip()
        if not token or len(token) > 16384:
            raise requests.RequestException("Wazuh returned an invalid authentication response.")
        return self._request("GET", self.manager_url + "/agents",
            headers={"Authorization": "Bearer " + token}, params={"offset": offset, "limit": limit}).json()

    def search_alerts(self, *, start, end, limit=100, search_after=None):
        if not 1 <= limit <= 500:
            raise ValueError("Invalid bounded alert pagination.")
        query = {"size": limit, "query": {"range": {"timestamp": {"gte": start.isoformat(), "lte": end.isoformat()}}},
            "sort": [{"timestamp": "asc"}], "track_total_hits": False}
        if search_after is not None:
            query["search_after"] = search_after
        return self._request("POST", f"{self.indexer_url}/{self.index_pattern}/_search",
            auth=self.indexer_auth, json=query).json()

    def agent_snapshot(self, *, maximum=10000):
        """Read bounded agent inventory and memberships, excluding Manager 000."""
        token = self._request('POST', self.manager_url + '/security/user/authenticate',
            auth=self.manager_auth, params={'raw': 'true'}).text.strip()
        if not token or len(token) > 16384:
            raise ValueError('Invalid Manager authentication result.')
        rows, expected, identities = [], None, set()
        for offset in range(0, maximum, 500):
            result = self._bounded_json('GET', self.manager_url + '/agents',
                headers={'Authorization': 'Bearer ' + token}, params={
                    'offset': offset, 'limit': min(500, maximum-offset), 'sort': '+id', 'q': 'id!=000'})
            data = result.get('data', {})
            items, total = data.get('affected_items'), data.get('total_affected_items')
            if (result.get('error', 0) or data.get('total_failed_items', 0)
                    or not isinstance(items, list) or type(total) is not int
                    or not 0 <= total <= maximum or expected is not None and total != expected):
                raise ValueError('Incomplete or oversized Manager inventory.')
            expected = total
            for item in items:
                identity = item.get('id') if isinstance(item, dict) else None
                if not isinstance(identity, str) or not identity or identity in identities or identity == '000':
                    raise ValueError('Invalid or repeated Manager agent.')
                identities.add(identity)
                rows.append(item)
            if len(rows) == expected:
                return rows
            if not items or len(rows) > expected:
                break
        raise ValueError('Manager did not return the complete inventory.')

    def _bounded_json(self, method, url, **kwargs):
        # Limit decompressed content before JSON parsing; never log responses.
        with self._request(method, url, stream=True, **kwargs) as response:
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 8 * 1024 * 1024:
                    raise SnapshotTooLarge('Wazuh response exceeds the import limit.')
            return json.loads(content)

    def sca_snapshot(self, *, agent_id):
        """Collect complete policy/check pages and recheck source scan identity.

        Manager has no snapshot transaction. Reject a changing scan rather than
        presenting a mixture as a complete assessment. Commands are never run.
        """
        from urllib.parse import quote
        if not isinstance(agent_id, str) or not re.fullmatch(r'[0-9]{3,8}', agent_id) or agent_id == '000':
            raise ValueError('Choose an endpoint agent ID.')
        token = self._request('POST', self.manager_url+'/security/user/authenticate',
            auth=self.manager_auth, params={'raw': 'true'}).text.strip()
        if not token or len(token) > 16384:
            raise ValueError('Invalid Manager authentication response.')
        started, used, requests_made = time.monotonic(), 0, 0
        def page(path, offset, limit, sort):
            nonlocal used, requests_made
            if time.monotonic()-started >= 60:
                raise SnapshotTooLarge('SCA read budget exceeded.')
            if requests_made:
                time.sleep(1)
            value = self._bounded_json('GET', self.manager_url+path,
                headers={'Authorization': 'Bearer '+token}, params={'offset': offset, 'limit': limit, 'sort': sort})
            requests_made += 1
            used += len(json.dumps(value).encode())
            if used > 32*1024*1024 or time.monotonic()-started > 60:
                raise SnapshotTooLarge('SCA read budget exceeded.')
            data = value.get('data', {})
            rows, total = data.get('affected_items'), data.get('total_affected_items')
            if value.get('error', 0) or data.get('total_failed_items', 0) or not isinstance(rows, list) or type(total) is not int or total < 0:
                raise ValueError('Incomplete SCA response.')
            return rows, total
        path = '/sca/'+agent_id
        policies, count = page(path, 0, 20, '+policy_id')
        if count > 20 or len(policies) != count:
            raise SnapshotTooLarge('The endpoint has too many SCA policies for one bounded snapshot.')
        identities, all_checks = set(), 0
        result = []
        for policy in policies:
            identity = policy.get('policy_id') if isinstance(policy, dict) else None
            total = policy.get('total_checks') if isinstance(policy, dict) else None
            if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9_.-]{0,159}', identity) or identity in identities or type(total) is not int or total < 0:
                raise ValueError('Invalid SCA policy identity or count.')
            identities.add(identity)
            all_checks += total
            if all_checks > 10000:
                raise SnapshotTooLarge('Too many SCA checks for this endpoint.')
            if any(type(policy.get(key)) is not int or policy[key] < 0 for key in ('pass', 'fail', 'invalid')) or sum(policy[key] for key in ('pass', 'fail', 'invalid')) != total:
                raise ValueError('Inconsistent SCA policy counts.')
            if not policy.get('end_scan') or not policy.get('hash_file'):
                raise ValueError('The source policy does not identify a completed scan.')
            checks, seen = [], set()
            for offset in range(0, max(1, total), 500):
                rows, expected = page(path+'/checks/'+quote(identity, safe=''), offset, 500, '+id')
                if expected != total or not rows and total or len(rows) > min(500, total-offset):
                    raise ValueError('Incomplete SCA check page.')
                for check in rows:
                    check_id = check.get('id') if isinstance(check, dict) else None
                    if not isinstance(check_id, (str, int)) or isinstance(check_id, bool) or not 1 <= len(str(check_id)) <= 80 or str(check_id) in seen:
                        raise ValueError('Repeated or invalid SCA check identity.')
                    if check.get('policy_id', identity) != identity:
                        raise ValueError('SCA checks belong to a different policy.')
                    seen.add(str(check_id)); checks.append(check)
            if len(checks) != total:
                raise ValueError('Incomplete SCA policy checks.')
            # Verify result totals as well as row counts against the policy.
            distribution = {name: sum(row.get('result') == name for row in checks) for name in ('passed', 'failed', 'not applicable')}
            if (distribution['passed'], distribution['failed'], distribution['not applicable']) != (policy['pass'], policy['fail'], policy['invalid']):
                raise ValueError('SCA results changed during collection.')
            result.append({'policy': policy, 'checks': checks})
        current, current_count = page(path, 0, 20, '+policy_id')
        keys = ('policy_id', 'hash_file', 'start_scan', 'end_scan', 'pass', 'fail', 'invalid', 'total_checks', 'score')
        def identity(rows):
            return sorted(tuple(str(row.get(key)) for key in keys) for row in rows)
        if current_count != count or len(current) != count or identity(current) != identity(policies):
            raise ValueError('The Manager SCA scan changed during collection; retry later.')
        return result

    def alert_snapshot(self, *, start, end, maximum=1000):
        """Read one complete, bounded search batch using index-read access only."""
        if not 1 <= maximum <= 5000:
            raise ValueError('Choose between 1 and 5000 alerts.')
        # One extra hit detects overflow. A bounded exact count proves that all
        # matches were returned without opening a cluster-level scroll context.
        result = self._bounded_json('POST', f'{self.indexer_url}/{self.index_pattern}/_search',
            auth=self.indexer_auth, params={'allow_partial_search_results': 'false'}, json={
                'size': maximum + 1, 'sort': ['_doc'], 'track_total_hits': maximum + 1, 'timeout': '10s',
                'query': {'range': {'timestamp': {'gte': start.isoformat(), 'lte': end.isoformat()}}},
                '_source': ['timestamp', 'agent', 'rule', 'decoder', 'location', 'data', 'full_log', 'syscheck']})
        if result.get('timed_out') or result.get('terminated_early') or result.get('_shards', {}).get('failed', 0):
            raise ValueError('Wazuh returned an incomplete snapshot.')
        hits = result.get('hits', {}).get('hits')
        total = result.get('hits', {}).get('total')
        if (not isinstance(hits, list) or not isinstance(total, dict)
                or type(total.get('value')) is not int or total['value'] < 0
                or total.get('relation') not in ('eq', 'gte')):
            raise ValueError('Invalid Wazuh snapshot count.')
        if len(hits) > maximum or total['value'] > maximum or total['relation'] != 'eq':
            raise SnapshotTooLarge('Too many alerts for this import; reduce the time window or increase its limit.')
        if total['value'] != len(hits):
            raise ValueError('Wazuh did not return every matching alert.')
        return hits

    def vulnerability_snapshot(self, *, index_pattern, agent_id, maximum=VULNERABILITY_MAX_FINDINGS,
            page_size=VULNERABILITY_PAGE_SIZE):
        """Read one endpoint from a fixed PIT, with bounded, paced pages.

        Keyword sorts avoid loading document-ID fielddata on older Indexers.
        Exact immutable counts and unique document identities prove completeness;
        a source with ambiguous boundary sort keys fails rather than losing rows.
        """
        if (not re.fullmatch(r'wazuh-states-vulnerabilities-[a-z0-9._*-]{1,120}', index_pattern)
                or not re.fullmatch(r'[0-9]{3,8}', agent_id) or agent_id == '000'
                or type(maximum) is not int or not 1 <= maximum <= VULNERABILITY_MAX_FINDINGS
                or type(page_size) is not int or not 1 <= page_size <= VULNERABILITY_PAGE_SIZE):
            raise ValueError('Choose a restricted vulnerability state index and endpoint.')
        pit_id, expected, cursor = None, None, None
        rows, identities, cursors = [], set(), set()
        byte_count, deadline = 0, time.monotonic() + VULNERABILITY_MAX_SECONDS
        sort = [{'_index': 'asc'}, *[{field: {'order': 'asc', 'missing': '_last', 'unmapped_type': 'keyword'}}
            for field in ('vulnerability.id', 'package.name', 'package.version', 'package.architecture', 'package.type')]]

        def valid_pit(value):
            return isinstance(value, str) and 0 < len(value) <= 65536 and value != '_all'

        def complete_shards(result):
            shards = result.get('_shards', {})
            return (isinstance(shards, dict) and type(shards.get('total')) is int and shards['total'] > 0
                and shards.get('successful') == shards['total'] and shards.get('failed') == 0)

        try:
            created = self._bounded_json('POST', f'{self.indexer_url}/{index_pattern}/_search/point_in_time',
                auth=self.indexer_auth, params={'keep_alive': '60s', 'allow_partial_pit_creation': 'false'})
            if not isinstance(created, dict):
                raise ValueError('Invalid vulnerability snapshot response.')
            pit_id = created.get('pit_id') if valid_pit(created.get('pit_id')) else None
            if not pit_id or not complete_shards(created):
                raise ValueError('The Indexer did not create a complete vulnerability snapshot.')
            while True:
                if time.monotonic() >= deadline:
                    raise SnapshotTooLarge('Vulnerability snapshot exceeded its time budget.')
                query = {'size': min(page_size, maximum), 'sort': sort, 'track_total_hits': maximum+1,
                    'timeout': '10s', 'pit': {'id': pit_id, 'keep_alive': '60s'},
                    'query': {'term': {'agent.id': agent_id}}, '_source': ['agent.id', 'package', 'vulnerability']}
                if cursor is not None:
                    query['search_after'] = cursor
                result = self._bounded_json('POST', self.indexer_url+'/_search', auth=self.indexer_auth,
                    params={'allow_partial_search_results': 'false'}, json=query)
                if not isinstance(result, dict):
                    raise ValueError('Invalid vulnerability snapshot page.')
                if 'pit_id' in result:
                    if not valid_pit(result['pit_id']):
                        raise ValueError('Invalid vulnerability snapshot reference.')
                    pit_id = result['pit_id']
                if (result.get('timed_out') or result.get('terminated_early') or not complete_shards(result)):
                    raise ValueError('Incomplete vulnerability snapshot page.')
                byte_count += len(json.dumps(result).encode())
                if byte_count > VULNERABILITY_MAX_BYTES or time.monotonic() >= deadline:
                    raise SnapshotTooLarge('Vulnerability snapshot exceeded its byte or time budget.')
                if not isinstance(result.get('hits'), dict):
                    raise ValueError('Invalid vulnerability snapshot hits.')
                hits, total = result['hits'].get('hits'), result['hits'].get('total')
                if (not isinstance(hits, list) or not isinstance(total, dict) or type(total.get('value')) is not int
                        or total['value'] < 0 or total.get('relation') not in ('eq', 'gte')):
                    raise ValueError('Invalid vulnerability snapshot count.')
                if total['value'] > maximum or total['relation'] != 'eq':
                    raise SnapshotTooLarge('Endpoint vulnerability inventory exceeds the safe snapshot limit.')
                if expected is None:
                    expected = total['value']
                if total['value'] != expected or len(hits) != min(query['size'], expected-len(rows)):
                    raise ValueError('Vulnerability pages did not return the complete fixed snapshot.')
                for hit in hits:
                    if not isinstance(hit, dict):
                        raise ValueError('Invalid vulnerability document.')
                    index, identity, source = hit.get('_index'), hit.get('_id'), hit.get('_source')
                    if (not isinstance(index, str) or not fnmatch.fnmatchcase(index, index_pattern)
                            or not isinstance(identity, str) or not 0 < len(identity) <= 1024
                            or not isinstance(source, dict) or not isinstance(source.get('agent'), dict)
                            or source['agent'].get('id') != agent_id or (index, identity) in identities):
                        raise ValueError('Repeated or out-of-scope vulnerability document.')
                    identities.add((index, identity))
                rows.extend(hits)
                if len(rows) == expected:
                    return rows
                cursor = hits[-1].get('sort') if hits else None
                if (not isinstance(cursor, list) or len(cursor) != len(sort)
                        or any(value is not None and (not isinstance(value, str) or len(value) > 1024) for value in cursor)
                        or tuple(cursor) in cursors):
                    raise ValueError('Vulnerability pagination did not advance safely.')
                cursors.add(tuple(cursor))
                time.sleep(1)
        finally:
            if pit_id:
                try:
                    # Release only our latest snapshot reference. If the network
                    # is unavailable, its short keep-alive expires automatically.
                    self._bounded_json('DELETE', self.indexer_url+'/_search/point_in_time',
                        auth=self.indexer_auth, json={'pit_id': [pit_id]})
                except (requests.RequestException, ValueError, OSError):
                    pass


def configured_provider(tenant, connection=None):
    from .models import WazuhConnection
    if connection is None:
        profiles = WazuhConnection.objects.filter(tenant=tenant)
        connection = profiles.filter(is_active=True).first()
        if connection is None and profiles.exists():
            raise ImproperlyConfigured("No active Wazuh connection profile is selected.")
    return WazuhProvider(tenant, connection=connection)


def test_connection(tenant, connection=None):
    """One explicit read-only probe, with actionable and sanitized results."""
    from datetime import timedelta
    from django.utils import timezone
    manager_ok = False
    stage = "Connection configuration"
    try:
        with configured_provider(tenant, connection=connection) as provider:
            stage = "Wazuh Manager authentication / inventory"
            agents = provider.agents(limit=1)
            if not isinstance(agents, dict) or agents.get("error", 0) != 0 or not isinstance(agents.get("data", {}).get("affected_items"), list):
                raise ValueError()
            manager_ok = True
            stage = "Wazuh Indexer search"
            now = timezone.now()
            alerts = provider.search_alerts(start=now - timedelta(minutes=15), end=now, limit=1)
            if not isinstance(alerts, dict) or not isinstance(alerts.get("hits", {}).get("hits"), list):
                raise ValueError()
        return {"ok": True, "manager_connected": True, "indexer_connected": True,
            "message": "Manager inventory and Indexer alert search succeeded. This connection test did not import records."}
    except ImproperlyConfigured as error:
        message = str(error)
    except requests.exceptions.SSLError:
        message = f"{stage}: TLS verification failed. Supply the correct trusted CA certificate."
    except requests.exceptions.Timeout:
        message = f"{stage}: connection timed out. Check the server's VPN, tunnel and firewall access."
    except requests.exceptions.HTTPError as error:
        code = error.response.status_code if error.response is not None else "error"
        message = f"{stage}: HTTP {code}. Check the service account, permissions and API URL."
    except requests.RequestException:
        message = f"{stage}: could not connect. Check the server's network access and API URL."
    except (ValueError, AttributeError, KeyError, OSError):
        message = f"{stage}: the response or certificate configuration was invalid. Check the API endpoint and trusted CA."
    return {"ok": False, "manager_connected": manager_ok, "indexer_connected": False, "message": message}
