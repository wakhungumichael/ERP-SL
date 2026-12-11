from unittest.mock import Mock, patch
from django.test import TestCase, SimpleTestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, ModuleDefinition, TenantModuleActivation, OrganizationMembership
from SL_SIEM.models import Endpoint, EndpointGroup, WazuhConnection
from SL_SIEM.inventory import sync_inventory
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.providers import WazuhProvider


def agent(identity='001', groups=None):
    return {'id': identity, 'name': 'Endpoint ' + identity, 'ip': '192.0.2.1', 'status': 'active',
        'group': ['Windows-Workstations'] if groups is None else groups,
        'os': {'name': 'Windows 11'}, 'version': 'v4.14.2', 'node_name': 'node01',
        'dateAdd': '2026-08-01T12:00:00Z', 'lastKeepAlive': '2026-12-11T09:00:00Z'}


class InventoryProviderTests(SimpleTestCase):
    def provider(self):
        provider = object.__new__(WazuhProvider)
        provider.manager_url = 'https://manager.example.test'
        provider.manager_auth = ('reader', 'fixture-secret')
        provider._request = Mock(return_value=Mock(text='fixture-token'))
        return provider

    def test_manager_pagination_uses_existing_agent_read_scope(self):
        provider = self.provider()
        rows = [agent(str(index).zfill(3)) for index in range(1, 502)]
        provider._bounded_json = Mock(side_effect=[{'data': {'affected_items': rows[:500], 'total_affected_items': 501}},
            {'data': {'affected_items': rows[500:], 'total_affected_items': 501}}])
        self.assertEqual(len(provider.agent_snapshot()), 501)
        self.assertEqual(provider._request.call_count, 1)
        calls = provider._bounded_json.call_args_list
        self.assertEqual([call.kwargs['params']['offset'] for call in calls], [0, 500])
        self.assertTrue(all(call.kwargs['params']['q'] == 'id!=000' for call in calls))

    def test_failed_partial_duplicate_and_over_limit_results_are_rejected(self):
        for response in [ {'error': 1, 'data': {'affected_items': [], 'total_affected_items': 0}},
                {'data': {'affected_items': [], 'total_affected_items': 2}},
                {'data': {'affected_items': [agent(), agent()], 'total_affected_items': 2}},
                {'data': {'affected_items': [agent('000')], 'total_affected_items': 1}},
                {'data': {'affected_items': [], 'total_affected_items': 10001}}]:
            provider = self.provider()
            provider._bounded_json = Mock(return_value=response)
            with self.assertRaises(ValueError):
                provider.agent_snapshot()


class InventoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='inventory-alpha', name='Alpha', status='active')
        cls.other = Tenant.objects.create(code='inventory-beta', name='Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
            WazuhConnection.objects.create(tenant=tenant, enabled=True, dedicated=True,
                manager_url='https://localhost:15500', indexer_url='https://localhost:19200')
        cls.user = get_user_model().objects.create_user(username='inventory.operator')
        OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, role='owner', is_default=True, is_org_admin=True)

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.provider = Mock()
        self.provider.agent_snapshot.return_value = [agent()]
        self.provider.__enter__ = Mock(return_value=self.provider)
        self.provider.__exit__ = Mock(return_value=False)
        self.patch = patch('SL_SIEM.inventory.WazuhProvider', return_value=self.provider)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_inventory_and_groups_are_tenant_scoped_idempotent_and_exportable(self):
        for _ in range(2):
            self.assertEqual(sync_inventory(self.tenant)['counts']['endpoints'], 1)
        endpoint = Endpoint.objects.get(tenant=self.tenant)
        self.assertFalse(endpoint.is_synthetic)
        self.assertEqual(endpoint.operating_system, 'Windows 11')
        self.assertEqual(endpoint.agent_version, 'v4.14.2')
        self.assertEqual(endpoint.cluster_node, 'node01')
        self.assertEqual(endpoint.endpoint_groups.get().name, 'Windows-Workstations')
        self.assertFalse(Endpoint.objects.filter(tenant=self.other).exists())
        sync_inventory(self.other)
        groups = self.client.get('/api/siem/groups/?source=wazuh')
        self.assertEqual(groups.status_code, 200, groups.data)
        self.assertEqual(groups.data['count'], 1)
        self.assertEqual(groups.data['results'][0]['endpoint_count'], 1)
        listing = self.client.get('/api/siem/endpoints/?source=wazuh&group=Windows-Workstations')
        self.assertEqual(listing.data['count'], 1)
        self.assertEqual(listing.data['results'][0]['groups'], ['Windows-Workstations'])
        self.assertEqual(self.client.get('/api/siem/endpoints/?source=wazuh&group=other').data['count'], 0)
        self.assertEqual(self.client.get('/api/siem/groups/?source=simulation').data['count'], 0)
        for format in ('csv', 'pdf'):
            result = self.client.get('/api/siem/groups/?source=wazuh&download=' + format)
            self.assertEqual(result.status_code, 200)
            self.assertGreater(len(result.content), 50)

    def test_removed_agents_preserve_evidence_records_but_not_current_membership(self):
        sync_inventory(self.tenant)
        self.provider.agent_snapshot.return_value = [agent('002', ['Linux-Servers'])]
        sync_inventory(self.tenant)
        old = Endpoint.objects.get(tenant=self.tenant, agent_id='001')
        self.assertFalse(old.inventory_present)
        self.assertFalse(old.endpoint_groups.exists())
        self.assertEqual(self.client.get('/api/siem/endpoints/?source=wazuh').data['count'], 1)
        groups = self.client.get('/api/siem/groups/?source=wazuh').data
        self.assertEqual([row['name'] for row in groups['results']], ['Linux-Servers'])

    def test_invalid_inventory_and_profile_edits_save_no_records(self):
        self.provider.agent_snapshot.return_value = [agent(), {**agent('002'), 'status': 'invalid'}]
        with self.assertRaises(ImportUnavailable):
            sync_inventory(self.tenant)
        self.assertFalse(Endpoint.objects.exists())
        def edited():
            WazuhConnection.objects.filter(tenant=self.tenant).update(updated_at=timezone.now())
            return [agent()]
        self.provider.agent_snapshot.side_effect = edited
        with self.assertRaisesRegex(ImportUnavailable, 'changed'):
            sync_inventory(self.tenant)
        self.assertFalse(Endpoint.objects.exists())

    def test_confirmation_and_inventory_permissions_are_required(self):
        result = self.client.post('/api/siem/connection/inventory/', {'confirm_sync': False}, format='json')
        self.assertEqual(result.status_code, 400)
        self.provider.agent_snapshot.assert_not_called()
        result = self.client.post('/api/siem/connection/inventory/', {'confirm_sync': True}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        reader = get_user_model().objects.create_user(username='inventory.noaccess')
        OrganizationMembership.objects.create(user=reader, tenant=self.tenant, is_default=True)
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get('/api/siem/groups/?source=wazuh').status_code, 403)
        self.assertEqual(self.client.post('/api/siem/connection/inventory/', {'confirm_sync': True}, format='json').status_code, 403)
