import copy
from datetime import timedelta
from unittest.mock import Mock, patch
import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, ModuleDefinition, TenantModuleActivation, OrganizationMembership
from SL_SIEM.models import Endpoint, WazuhConnection, VulnerabilityFinding, VulnerabilityNote, WazuhVulnerabilityState
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.providers import WazuhProvider, SnapshotTooLarge
from SL_SIEM.vulnerabilities import sync_vulnerabilities, next_endpoint
from SL_SIEM.account_setup import SetupError, indexer_role
from SL_SIEM.vulnerability_access import VulnerabilityReaderAccess


def document(identity='finding-1', agent='001'):
    return {'_index': 'wazuh-states-vulnerabilities-test', '_id': identity, '_source': {
        'agent': {'id': agent}, 'package': {'name': 'Example Browser', 'version': '1.0', 'architecture': 'x86_64'},
        'vulnerability': {'id': 'CVE-2026-12345', 'severity': 'High', 'score': {'base': 8.8},
            'detected_at': '2026-12-01T01:00:00Z', 'published_at': '2026-11-01T01:00:00Z',
            'description': 'Fixture package vulnerability', 'under_evaluation': False,
            'scanner': {'condition': 'Package less than 2.0', 'reference': 'https://example.test/CVE-2026-12345'}}}}


class VulnerabilityProviderTests(SimpleTestCase):
    def setUp(self):
        self.sleep = patch('SL_SIEM.providers.time.sleep').start()
        self.addCleanup(patch.stopall)

    def page(self, identities=('finding-1',), *, total=None, agent='001', **extra):
        hits = []
        for identity in identities:
            hit = document(identity, agent=agent)
            hit['sort'] = [hit['_index'], identity, 'Example Browser', '1.0', 'x86_64', None]
            hits.append(hit)
        return {'_shards': {'total': 1, 'successful': 1, 'failed': 0},
            'hits': {'total': {'value': len(hits) if total is None else total, 'relation': 'eq'}, 'hits': hits}, **extra}

    def provider(self):
        provider = object.__new__(WazuhProvider)
        provider.indexer_url, provider.indexer_auth = 'https://indexer.example.test', ('fixture', 'not-live')
        provider.pages = [self.page()]
        provider.created = {'pit_id': 'fixture-pit', '_shards': {'total': 1, 'successful': 1, 'failed': 0}}
        def request(method, url, **kwargs):
            if method == 'DELETE':
                return {'pits': [{'pit_id': 'fixture-pit', 'successful': True}]}
            if url.endswith('/_search/point_in_time'):
                return provider.created
            self.assertTrue(provider.pages, 'No extra search requests should be issued.')
            page = provider.pages.pop(0)
            if isinstance(page, BaseException):
                raise page
            return page
        provider._bounded_json = Mock(side_effect=request)
        return provider

    def test_state_query_is_endpoint_scoped_bounded_and_read_only(self):
        provider = self.provider()
        self.assertEqual(len(provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')), 1)
        args = provider._bounded_json.call_args_list[1]
        self.assertEqual(args.args[0], 'POST')
        self.assertEqual(args.kwargs['json']['query'], {'term': {'agent.id': '001'}})
        self.assertEqual(args.kwargs['json']['size'], 500)
        self.assertEqual(args.kwargs['json']['pit']['id'], 'fixture-pit')
        self.assertNotIn('_id', str(args.kwargs['json']['sort']))
        self.assertEqual(args.kwargs['json']['timeout'], '10s')
        self.assertEqual(args.kwargs['params']['allow_partial_search_results'], 'false')
        cleanup = provider._bounded_json.call_args
        self.assertEqual(cleanup.args[0], 'DELETE')
        self.assertEqual(cleanup.kwargs['json'], {'pit_id': ['fixture-pit']})

    def test_partial_oversized_and_unsafe_sources_are_rejected(self):
        for response in (self.page(timed_out=True), self.page(_shards={'total': 1, 'successful': 0, 'failed': 1}),
                self.page((), total=2)):
            provider = self.provider()
            provider.pages = [response]
            with self.assertRaises(ValueError):
                provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
            self.assertEqual(provider._bounded_json.call_args.args[0], 'DELETE')
        provider = self.provider()
        provider.pages = [self.page((), total=20001)]
        with self.assertRaises(SnapshotTooLarge):
            provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
        for pattern in ('*', '_all', 'wazuh-alerts-4.x-*', '../_all'):
            with self.assertRaises(ValueError):
                provider.vulnerability_snapshot(index_pattern=pattern, agent_id='001')

    def test_large_endpoint_uses_paced_pages_and_latest_snapshot_reference(self):
        provider = self.provider()
        provider.pages = [self.page(('a', 'b'), total=3, pit_id='renewed-pit'), self.page(('c',), total=3)]
        rows = provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001', page_size=2)
        self.assertEqual([row['_id'] for row in rows], ['a', 'b', 'c'])
        calls = provider._bounded_json.call_args_list
        self.assertEqual(calls[2].kwargs['json']['search_after'], rows[1]['sort'])
        self.assertEqual(calls[2].kwargs['json']['pit']['id'], 'renewed-pit')
        self.assertEqual(calls[-1].kwargs['json'], {'pit_id': ['renewed-pit']})
        self.sleep.assert_called_once_with(1)

    def test_snapshot_larger_than_old_5000_limit_is_complete(self):
        provider = self.provider()
        provider.pages = [self.page(tuple(f'finding-{number:05d}' for number in range(offset, min(offset+500, 5412))), total=5412)
            for offset in range(0, 5412, 500)]
        rows = provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
        self.assertEqual(len(rows), 5412)
        self.assertEqual(len({row['_id'] for row in rows}), 5412)
        self.assertEqual(provider._bounded_json.call_count, 13)
        self.assertEqual(self.sleep.call_count, 10)

    def test_empty_snapshot_and_exact_multiple_pages_need_no_extra_search(self):
        provider = self.provider()
        provider.pages = [self.page(())]
        self.assertEqual(provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001'), [])
        self.assertEqual(provider._bounded_json.call_count, 3)
        provider = self.provider()
        provider.pages = [self.page(('a', 'b'), total=4), self.page(('c', 'd'), total=4)]
        self.assertEqual(len(provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001', page_size=2)), 4)
        self.assertEqual(provider._bounded_json.call_count, 4)

    def test_page_failure_count_changes_duplicates_and_boundary_gaps_are_not_complete(self):
        for later in (requests.Timeout('private-source'), self.page(('c',), total=4),
                self.page(('b',), total=3), self.page((), total=3), self.page(('c',), total=3, timed_out=True)):
            with self.subTest(later=type(later).__name__):
                provider = self.provider()
                provider.pages = [self.page(('a', 'b'), total=3), later]
                with self.assertRaises((ValueError, requests.Timeout)):
                    provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001', page_size=2)
                self.assertEqual(provider._bounded_json.call_args.args[0], 'DELETE')

    def test_wrong_endpoint_index_and_partial_creation_are_rejected(self):
        for page in (self.page(agent='002'), self.page()):
            provider = self.provider()
            if page['hits']['hits'][0]['_source']['agent']['id'] == '001':
                page['hits']['hits'][0]['_index'] = 'private-other-index'
            provider.pages = [page]
            with self.assertRaises(ValueError):
                provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
        provider = self.provider()
        provider.created['_shards']['failed'] = 1
        with self.assertRaises(ValueError):
            provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
        self.assertEqual(provider._bounded_json.call_count, 2)
        self.assertEqual(provider._bounded_json.call_args.args[0], 'DELETE')

    def test_count_byte_time_and_cursor_limits_fail_closed_and_release_snapshot(self):
        for budget in ('bytes', 'time', 'cursor'):
            provider = self.provider()
            provider.pages = [self.page(('a',), total=2)]
            if budget == 'cursor':
                provider.pages[0]['hits']['hits'][0]['sort'] = ['invalid']
            with patch('SL_SIEM.providers.VULNERABILITY_MAX_BYTES', 1 if budget == 'bytes' else 1000000), \
                    patch('SL_SIEM.providers.time.monotonic', side_effect=[0, 121] if budget == 'time' else lambda: 0):
                with self.assertRaises(ValueError):
                    provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001', page_size=1)
            self.assertEqual(provider._bounded_json.call_args.args[0], 'DELETE')

    def test_interruption_releases_only_owned_snapshot(self):
        provider = self.provider()
        provider.pages = [KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            provider.vulnerability_snapshot(index_pattern='wazuh-states-vulnerabilities-*', agent_id='001')
        self.assertEqual(provider._bounded_json.call_args.kwargs['json'], {'pit_id': ['fixture-pit']})


class VulnerabilitySyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='vulnerability-alpha', name='Vulnerability Alpha', status='active')
        cls.other = Tenant.objects.create(code='vulnerability-beta', name='Vulnerability Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
            WazuhConnection.objects.create(tenant=tenant, enabled=True, dedicated=True, vulnerabilities_enabled=True,
                manager_url='https://manager.example.test', indexer_url='https://indexer.example.test',
                manager_user='reader', indexer_user='reader')
        cls.endpoint = Endpoint.objects.create(tenant=cls.tenant, provider='wazuh', agent_id='001', hostname='vuln-host',
            operating_system='Linux', status='active', is_synthetic=False)
        cls.foreign = Endpoint.objects.create(tenant=cls.other, provider='wazuh', agent_id='002', hostname='foreign-host',
            operating_system='Linux', status='active', is_synthetic=False)
        cls.user = get_user_model().objects.create_user(username='vulnerability.operator')
        cls.outsider = get_user_model().objects.create_user(username='foreign.operator')
        OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, role='owner', is_default=True, is_org_admin=True)
        OrganizationMembership.objects.create(user=cls.outsider, tenant=cls.other, role='owner', is_default=True, is_org_admin=True)

    def setUp(self):
        cache.clear()
        self.provider = Mock()
        self.provider.__enter__ = Mock(return_value=self.provider)
        self.provider.__exit__ = Mock(return_value=False)
        self.provider.vulnerability_snapshot.return_value = [document()]
        self.patcher = patch('SL_SIEM.vulnerabilities.WazuhProvider', return_value=self.provider)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def sync(self):
        return sync_vulnerabilities(self.tenant, endpoint=self.endpoint)

    def test_failed_large_endpoint_does_not_starve_unattempted_or_older_due_endpoints(self):
        now = timezone.now()
        Endpoint.objects.filter(pk=self.endpoint.pk).update(inventory_present=True)
        second = Endpoint.objects.create(tenant=self.tenant, provider='wazuh', agent_id='003', hostname='next-host',
            operating_system='Linux', status='active', is_synthetic=False, inventory_present=True)
        WazuhVulnerabilityState.objects.create(endpoint=self.endpoint, status='failed',
            last_attempt_at=now-timedelta(minutes=5), next_attempt_at=now-timedelta(seconds=1))
        self.assertEqual(next_endpoint(self.tenant), second)
        WazuhVulnerabilityState.objects.create(endpoint=second, status='success',
            last_attempt_at=now-timedelta(hours=2), synced_at=now-timedelta(hours=2), next_attempt_at=now-timedelta(hours=1))
        self.assertEqual(next_endpoint(self.tenant), second)
        WazuhVulnerabilityState.objects.filter(endpoint=second).update(lease_until=now+timedelta(minutes=1))
        self.assertEqual(next_endpoint(self.tenant), self.endpoint)

    def test_complete_snapshots_upsert_distinct_packages_and_reconcile_only_this_endpoint(self):
        second = document('finding-2')
        second['_source']['package']['version'] = '0.9'
        self.provider.vulnerability_snapshot.return_value = [document(), second]
        result = self.sync()
        self.assertEqual(result['counts']['created'], 2)
        finding = VulnerabilityFinding.objects.get(source_id__isnull=False, package_version='1.0')
        self.assertEqual(finding.cvss_score, 8.8)
        self.assertFalse(finding.is_synthetic)
        self.assertEqual(finding.severity, 'high')
        self.assertEqual(self.sync()['counts']['created'], 0)
        self.provider.vulnerability_snapshot.return_value = [document()]
        result = self.sync()
        self.assertEqual(result['counts']['no_longer_reported'], 1)
        self.assertEqual(VulnerabilityFinding.objects.filter(status='open').count(), 1)
        self.assertFalse(VulnerabilityFinding.objects.filter(tenant=self.other).exists())
        self.assertEqual(WazuhVulnerabilityState.objects.get(endpoint=self.endpoint).counts['received'], 1)

    def test_failed_partial_or_wrong_endpoint_snapshot_preserves_existing_findings(self):
        self.sync()
        for error in (SnapshotTooLarge('private-source'), requests.Timeout('private-source'), requests.HTTPError('private-source', response=Mock(status_code=403))):
            self.provider.vulnerability_snapshot.side_effect = error
            with self.assertRaises(ImportUnavailable) as caught:
                self.sync()
            self.assertNotIn('private-source', str(caught.exception))
            self.assertEqual(VulnerabilityFinding.objects.get().status, 'open')
            self.assertIsNone(WazuhVulnerabilityState.objects.get().lease_until)
        self.provider.vulnerability_snapshot.side_effect = None
        self.provider.vulnerability_snapshot.return_value = [document(), document('wrong', agent='002')]
        with self.assertRaises(ImportUnavailable):
            self.sync()
        self.assertEqual(VulnerabilityFinding.objects.count(), 1)

    def test_failure_after_first_page_preserves_findings_and_remediation_history(self):
        self.sync()
        finding = VulnerabilityFinding.objects.get()
        finding.remediation_status, finding.assigned_to = 'planned', self.user
        finding.save(update_fields=['remediation_status', 'assigned_to'])
        VulnerabilityNote.objects.create(tenant=self.tenant, finding=finding, text='Approved patch plan.',
            from_status='new', to_status='planned', is_synthetic=False)
        original_snapshot = finding.source_synced_at
        provider = object.__new__(WazuhProvider)
        provider.indexer_url, provider.indexer_auth = 'https://indexer.example.test', ('fixture', 'not-live')
        first = document()
        first['sort'] = [first['_index'], 'CVE-2026-12345', 'Example Browser', '1.0', 'x86_64', None]
        provider._bounded_json = Mock(side_effect=[
            {'pit_id': 'fixture-pit', '_shards': {'total': 1, 'successful': 1, 'failed': 0}},
            {'_shards': {'total': 1, 'successful': 1, 'failed': 0},
                'hits': {'total': {'value': 2, 'relation': 'eq'}, 'hits': [first]}},
            requests.Timeout('private-source'), {'pits': [{'successful': True}]}])
        self.provider.vulnerability_snapshot.side_effect = lambda **kwargs: provider.vulnerability_snapshot(page_size=1, **kwargs)
        with patch('SL_SIEM.providers.time.sleep'), self.assertRaises(ImportUnavailable):
            self.sync()
        finding.refresh_from_db()
        self.assertEqual(VulnerabilityFinding.objects.count(), 1)
        self.assertEqual(finding.status, 'open')
        self.assertEqual(finding.remediation_status, 'planned')
        self.assertEqual(finding.assigned_to_id, self.user.pk)
        self.assertEqual(finding.source_synced_at, original_snapshot)
        self.assertEqual(VulnerabilityNote.objects.get().text, 'Approved patch plan.')
        self.assertEqual(provider._bounded_json.call_args.args[0], 'DELETE')

    def test_foreign_endpoint_concurrent_settings_and_running_lease_are_rejected(self):
        with self.assertRaises(ImportUnavailable):
            sync_vulnerabilities(self.tenant, endpoint=self.foreign)
        self.provider.vulnerability_snapshot.assert_not_called()
        WazuhVulnerabilityState.objects.create(endpoint=self.endpoint, lease_until=timezone.now()+timedelta(minutes=2))
        with self.assertRaises(ImportUnavailable):
            self.sync()
        self.provider.vulnerability_snapshot.assert_not_called()
        WazuhVulnerabilityState.objects.all().delete()
        def change(**kwargs):
            WazuhConnection.objects.filter(tenant=self.tenant).update(updated_at=timezone.now()+timedelta(seconds=1))
            return [document()]
        self.provider.vulnerability_snapshot.side_effect = change
        with self.assertRaisesMessage(ImportUnavailable, 'connection changed'):
            self.sync()
        self.assertFalse(VulnerabilityFinding.objects.exists())

    def test_unknown_severity_and_invalid_scores_are_not_treated_as_low_risk(self):
        row = document()
        row['_source']['vulnerability']['severity'] = 'Unknown'
        self.provider.vulnerability_snapshot.return_value = [row]
        self.sync()
        self.assertEqual(VulnerabilityFinding.objects.get().severity, 'unknown')
        row['_source']['vulnerability']['score']['base'] = float('nan')
        with self.assertRaises(ImportUnavailable):
            self.sync()
        self.assertEqual(VulnerabilityFinding.objects.get().cvss_score, 8.8)

    def test_remediation_ownership_notes_and_close_verification_preserve_source_truth(self):
        self.sync()
        finding = VulnerabilityFinding.objects.get()
        path = f'/api/siem/vulnerabilities/{finding.pk}/?source=wazuh'
        response = self.client.patch(path, {'remediation_status': 'planned', 'assigned_to': self.user.pk,
            'due_date': '2026-12-31', 'note': 'Test approved package update.'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'open')
        self.assertEqual(response.data['assigned_to_name'], self.user.username)
        self.assertEqual(VulnerabilityNote.objects.count(), 1)
        self.assertEqual(self.client.patch(path, {'remediation_status': 'closed', 'note': 'Assumed fixed'}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(path, {'assigned_to': self.outsider.pk, 'note': 'Wrong tenant'}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(path, {'note': '   '}, format='json').status_code, 400)
        self.sync()
        finding.refresh_from_db()
        self.assertEqual(finding.remediation_status, 'planned')
        self.assertEqual(finding.assigned_to_id, self.user.pk)
        self.provider.vulnerability_snapshot.return_value = []
        self.sync()
        self.assertEqual(self.client.patch(path, {'remediation_status': 'closed', 'note': 'Verified complete source snapshot no longer reports finding.'}, format='json').status_code, 200)
        self.provider.vulnerability_snapshot.return_value = [document()]
        self.sync()
        finding.refresh_from_db()
        self.assertEqual(finding.status, 'open')
        self.assertEqual(finding.remediation_status, 'new')
        self.assertEqual(VulnerabilityNote.objects.filter(finding=finding).count(), 3)
        self.assertEqual(self.client.get(f'/api/siem/vulnerabilities/{finding.pk}/?source=simulation').status_code, 404)

    def test_sync_requires_confirmation_and_get_makes_no_network_calls(self):
        response = self.client.post('/api/siem/connection/vulnerabilities/', {'operation': 'sync'}, format='json')
        self.assertEqual(response.status_code, 400)
        response = self.client.get('/api/siem/connection/vulnerabilities/')
        self.assertEqual(response.status_code, 200)
        self.provider.vulnerability_snapshot.assert_not_called()
        invalid = self.client.post('/api/siem/connection/vulnerabilities/', {'operation': 'configure', 'enabled': True, 'index_pattern': '*'}, format='json')
        self.assertEqual(invalid.status_code, 400)

    def test_view_only_role_cannot_sync_configure_or_change_remediation(self):
        self.sync()
        viewer = get_user_model().objects.create_user(username='vulnerability.viewer')
        group = Group.objects.create(name=f'tenant:{self.tenant.pk}:Vulnerability viewer')
        group.permissions.add(Permission.objects.get(content_type__app_label='SL_SIEM', codename='view_vulnerabilityfinding'))
        viewer.groups.add(group)
        OrganizationMembership.objects.create(user=viewer, tenant=self.tenant, role='member',
            role_group_name=group.name, active_role_group_name=group.name, is_default=True)
        self.client.force_authenticate(viewer)
        self.assertEqual(self.client.get('/api/siem/vulnerabilities/?source=wazuh').status_code, 200)
        self.assertEqual(self.client.post('/api/siem/connection/vulnerabilities/', {'operation': 'sync', 'confirm_sync': True}, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/siem/connection/vulnerabilities/', {'operation': 'configure', 'enabled': True}, format='json').status_code, 403)
        finding = VulnerabilityFinding.objects.get()
        self.assertEqual(self.client.patch(f'/api/siem/vulnerabilities/{finding.pk}/?source=wazuh', {'note': 'Unauthorized'}, format='json').status_code, 403)


class ReaderAccessTests(SimpleTestCase):
    def fixtures(self, shared=False):
        connection = Mock(index_pattern='wazuh-alerts-4.x-*', vulnerability_index_pattern='wazuh-states-vulnerabilities-*', indexer_user='sl_siem_fixture_idx')
        role_name = 'sl_siem_fixture_alerts'
        store = {'role': indexer_role(connection.index_pattern), 'puts': []}
        def admin_call(method, path, **kwargs):
            if path.endswith('/internalusers'):
                users = {connection.indexer_user: {'opendistro_security_roles': [role_name], 'backend_roles': []}}
                if shared:
                    users['another-user'] = {'opendistro_security_roles': [role_name]}
                return users
            if '/rolesmapping/' in path:
                return None
            if '/roles/' in path:
                if method == 'PUT':
                    store['role'] = copy.deepcopy(kwargs['json'])
                    store['puts'].append(copy.deepcopy(kwargs['json']))
                    return {}
                return {role_name: copy.deepcopy(store['role'])}
            raise AssertionError('Unexpected request')
        admin = Mock()
        admin.request.side_effect = admin_call
        reader = Mock()
        reader.request.side_effect = lambda method, path, **kwargs: {'roles': [role_name], 'backend_roles': []} if path.endswith('/account') else {'hits': {'hits': []}}
        return connection, admin, reader, store

    def test_only_dedicated_reader_gets_state_index_read_permission(self):
        connection, admin, reader, store = self.fixtures()
        access = VulnerabilityReaderAccess(admin, reader, connection)
        access.apply()
        self.assertEqual(store['role'], indexer_role(connection.index_pattern, connection.vulnerability_index_pattern))
        self.assertEqual(store['role']['cluster_permissions'], [])
        self.assertEqual(len(store['puts']), 1)
        access.apply()
        self.assertEqual(len(store['puts']), 1)

    def test_shared_or_globally_privileged_readers_are_rejected_before_writes(self):
        connection, admin, reader, store = self.fixtures(shared=True)
        with self.assertRaisesMessage(SetupError, 'shared'):
            VulnerabilityReaderAccess(admin, reader, connection).apply()
        self.assertFalse(store['puts'])
        connection, admin, reader, store = self.fixtures()
        reader.request.side_effect = None
        reader.request.return_value = {'roles': ['sl_siem_fixture_alerts', 'own_index'], 'backend_roles': []}
        with self.assertRaises(SetupError):
            VulnerabilityReaderAccess(admin, reader, connection).apply()
        self.assertFalse(store['puts'])

    def test_unverified_state_read_can_restore_only_the_original_role(self):
        connection, admin, reader, store = self.fixtures()
        original_call = reader.request.side_effect
        def fail(method, path, **kwargs):
            if path.endswith('/_search'):
                raise SetupError('State index not found')
            return original_call(method, path, **kwargs)
        reader.request.side_effect = fail
        access = VulnerabilityReaderAccess(admin, reader, connection)
        with self.assertRaises(SetupError):
            access.apply()
        access.restore()
        self.assertEqual(store['role'], indexer_role(connection.index_pattern))
        self.assertEqual(len(store['puts']), 2)

    def test_unsafe_state_patterns_are_never_provisioned(self):
        for pattern in ('*', '_all', 'wazuh-alerts-4.x-*'):
            with self.assertRaises(SetupError):
                indexer_role('wazuh-alerts-4.x-*', pattern)
