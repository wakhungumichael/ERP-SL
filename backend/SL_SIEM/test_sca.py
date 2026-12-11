import copy
from datetime import timedelta
from unittest.mock import Mock, patch
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, ModuleDefinition, TenantModuleActivation, OrganizationMembership
from SL_SIEM.models import WazuhConnection, Endpoint, ScaPolicy, ScaCheck, ScaSyncState
from SL_SIEM.providers import WazuhProvider, SnapshotTooLarge
from SL_SIEM.sca import sync_sca
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.sca_access import ScaReaderAccess, sca_policy
from SL_SIEM.account_setup import SetupError, manager_policy


POLICY = {'policy_id': 'cis_fixture', 'name': 'Fixture baseline', 'pass': 1, 'fail': 1, 'invalid': 0,
    'total_checks': 2, 'score': 50, 'hash_file': 'a'*64,
    'start_scan': '2026-12-01T00:00:00Z', 'end_scan': '2026-12-01T00:01:00Z'}
CHECKS = [{'id': 1, 'title': 'Passing fixture', 'result': 'passed', 'policy_id': 'cis_fixture'},
    {'id': 2, 'title': 'Failing fixture', 'result': 'failed', 'policy_id': 'cis_fixture', 'remediation': 'Use the approved change process.'}]


def response(items, total=None):
    return {'error': 0, 'data': {'affected_items': items, 'total_affected_items': len(items) if total is None else total, 'total_failed_items': 0}}


class ScaProviderTests(SimpleTestCase):
    def provider(self, pages=None):
        provider = object.__new__(WazuhProvider)
        provider.manager_url = 'https://manager.example.test'
        provider.manager_auth = ('fixture', 'not-live')
        provider._request = Mock(return_value=Mock(text='fixture-token'))
        provider._bounded_json = Mock(side_effect=pages or [response([copy.deepcopy(POLICY)]), response(copy.deepcopy(CHECKS)), response([copy.deepcopy(POLICY)])])
        return provider

    @patch('SL_SIEM.providers.time.sleep')
    def test_complete_source_read_is_paced_scoped_and_rechecked(self, sleep):
        provider = self.provider()
        result = provider.sca_snapshot(agent_id='001')
        self.assertEqual(len(result[0]['checks']), 2)
        self.assertEqual(provider._request.call_args.args[0], 'POST')
        calls = provider._bounded_json.call_args_list
        self.assertTrue(all(call.args[0] == 'GET' for call in calls))
        self.assertEqual(calls[1].args[1], 'https://manager.example.test/sca/001/checks/cis_fixture')
        self.assertEqual(calls[0].args[1], calls[-1].args[1])
        self.assertEqual(sleep.call_count, 2)

    @patch('SL_SIEM.providers.time.sleep')
    def test_incomplete_duplicate_wrong_policy_and_changing_scan_rejected(self, _sleep):
        changed = {**POLICY, 'end_scan': '2026-12-01T01:00:00Z'}
        for checks, final in ((CHECKS[:1], POLICY), ([CHECKS[0],CHECKS[0]], POLICY),
                ([CHECKS[0],{**CHECKS[1],'policy_id':'foreign'}], POLICY), (CHECKS, changed),
                ([CHECKS[0],{**CHECKS[1],'result':'passed'}], POLICY)):
            provider = self.provider([response([POLICY]), response(checks,total=2), response([final])])
            with self.assertRaises(ValueError):
                provider.sca_snapshot(agent_id='001')

    @patch('SL_SIEM.providers.time.sleep')
    def test_limits_and_unsafe_ids_fail_closed(self, _sleep):
        for agent in ('000', '../agents', 'not-agent'):
            with self.assertRaises(ValueError):
                self.provider().sca_snapshot(agent_id=agent)
        with self.assertRaises(SnapshotTooLarge):
            self.provider([response([POLICY], total=21)]).sca_snapshot(agent_id='001')
        with self.assertRaises(ValueError):
            self.provider([response([{**POLICY,'policy_id':'../agents'}])]).sca_snapshot(agent_id='001')

    @patch('SL_SIEM.providers.time.sleep')
    def test_empty_policy_list_is_complete_without_fake_score(self, _sleep):
        provider = self.provider([response([]),response([])])
        self.assertEqual(provider.sca_snapshot(agent_id='001'), [])


class ScaSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem',defaults={'name':'SIEM','category':'shared'})
        cls.tenant = Tenant.objects.create(code='sca-alpha',name='SCA Alpha',status='active')
        cls.other = Tenant.objects.create(code='sca-beta',name='SCA Beta',status='active')
        for tenant in (cls.tenant,cls.other):
            TenantModuleActivation.objects.create(tenant=tenant,module=module,status='enabled')
        cls.connection = WazuhConnection.objects.create(tenant=cls.tenant,enabled=True,dedicated=True,sca_enabled=True,
            manager_url='https://manager.example.test',indexer_url='https://indexer.example.test')
        cls.endpoint = Endpoint.objects.create(tenant=cls.tenant,agent_id='001',hostname='sca-host',operating_system='Linux',provider='wazuh',is_synthetic=False,status='active')
        cls.user = get_user_model().objects.create_user(username='sca.owner')
        OrganizationMembership.objects.create(tenant=cls.tenant,user=cls.user,is_default=True,is_org_admin=True)

    def setUp(self):
        cache.clear()
        self.provider = Mock()
        self.provider.__enter__ = Mock(return_value=self.provider)
        self.provider.__exit__ = Mock(return_value=False)
        self.provider.sca_snapshot.return_value = [{'policy':copy.deepcopy(POLICY),'checks':copy.deepcopy(CHECKS)}]
        self.patch = patch('SL_SIEM.sca.WazuhProvider',return_value=self.provider)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.client = APIClient(); self.client.force_authenticate(self.user)

    def test_complete_snapshot_and_api_source_isolation(self):
        result = sync_sca(self.tenant,endpoint=self.endpoint)
        self.assertEqual(result['counts'],{'policies':1,'checks':2,'failed':1})
        policy = ScaPolicy.objects.get()
        response = self.client.get('/api/siem/sca/policies/?source=wazuh')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['count'],1)
        response = self.client.get(f'/api/siem/sca/policies/{policy.pk}/checks/?source=wazuh&result=failed')
        self.assertEqual(response.data['count'],1)
        self.assertEqual(response.data['results'][0]['check_id'],'2')
        self.assertEqual(self.client.get('/api/siem/sca/policies/?source=simulation').data['count'],0)
        self.assertEqual(self.client.get(f'/api/siem/sca/policies/{policy.pk}/checks/?source=simulation').status_code,404)
        self.assertFalse(ScaPolicy.objects.filter(tenant=self.other).exists())

    def test_partial_failure_preserves_previous_checks_and_releases_lease(self):
        sync_sca(self.tenant,endpoint=self.endpoint)
        policy = ScaPolicy.objects.get()
        self.provider.sca_snapshot.side_effect = ValueError('private source response')
        with self.assertRaises(ImportUnavailable) as error:
            sync_sca(self.tenant,endpoint=self.endpoint)
        self.assertNotIn('private source',str(error.exception))
        self.assertTrue(ScaPolicy.objects.filter(pk=policy.pk).exists())
        self.assertEqual(ScaCheck.objects.count(),2)
        self.assertIsNone(ScaSyncState.objects.get().lease_until)

    def test_changed_connection_cannot_publish_snapshot(self):
        def read(**kwargs):
            WazuhConnection.objects.filter(pk=self.connection.pk).update(updated_at=timezone.now()+timedelta(seconds=1))
            return [{'policy':POLICY,'checks':CHECKS}]
        self.provider.sca_snapshot.side_effect = read
        with self.assertRaises(ImportUnavailable):
            sync_sca(self.tenant,endpoint=self.endpoint)
        self.assertFalse(ScaPolicy.objects.exists())


class ScaScopeTests(SimpleTestCase):
    def access(self, extra_policy=None, shared=False):
        admin, reader = Mock(), Mock()
        user={'id':10,'username':'sl_siem_fixture_mgr','roles':[20],'allow_run_as':False}
        role={'id':20,'name':'sl_siem_fixture_inventory','policies':[30], 'rules':[]}
        state={'linked':False}
        def items(method,path,**kwargs):
            if path=='/security/users': return [user]+([dict(user,username='other')] if shared else [])
            if path=='/security/roles': return [{**role,'policies':[30,31] if state['linked'] else [30]}]
            if path=='/security/policies':
                if method=='POST': return [{'id':31}]
                if method=='DELETE': return [{'id':31}]
                if 'q' in kwargs.get('params',{}): return []
                return [{'id':30,'policy':extra_policy or manager_policy()}]
            if '/policies' in path:
                state['linked'] = method=='POST'; return [{'id':20}]
            raise AssertionError(path)
        admin.request.return_value={'data':{'rbac_mode':'white'}}
        admin.manager_items.side_effect=items
        def reader_items(method,path,**kwargs):
            if path=='/security/users/me': return [{'id':10,'username':'sl_siem_fixture_mgr','roles':[{'id':20,'name':'sl_siem_fixture_inventory'}]}]
            if path=='/agents': return [{'id':'001'}]
            if path=='/sca/001': return [POLICY]
            raise AssertionError(path)
        reader.manager_items.side_effect=reader_items
        return ScaReaderAccess(admin,reader,Mock(manager_user='sl_siem_fixture_mgr')),state

    def test_separate_read_policy_link_and_rollback_preserve_inventory_policy(self):
        access,state = self.access()
        access.apply()
        self.assertTrue(state['linked'])
        call = next(c for c in access.admin.manager_items.call_args_list if c.args==('POST','/security/policies'))
        self.assertEqual(call.kwargs['json']['policy'],sca_policy())
        access.restore()
        self.assertFalse(state['linked'])
        self.assertFalse(any(c.args[0]=='PUT' for c in access.admin.manager_items.call_args_list))

    def test_shared_role_or_unexpected_policy_refused_before_changes(self):
        for kwargs in ({'shared':True},{'extra_policy':{'actions':['agent:delete'],'resources':['agent:id:*'],'effect':'allow'}}):
            access,state = self.access(**kwargs)
            with self.assertRaises(SetupError): access.apply()
            self.assertFalse(state['linked'])
            self.assertTrue(all(c.args[0]=='GET' for c in access.admin.manager_items.call_args_list))
