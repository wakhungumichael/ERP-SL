import base64
import io
import json
import uuid
from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, OrganizationMembership, ModuleDefinition, TenantModuleActivation
from Platform_Core.credentials import decrypt_credential
from SL_SIEM.models import (Endpoint, EndpointGroup, WazuhConnection, WazuhManagementProfile,
    WazuhManagementOperation)
from SL_SIEM.endpoint_management import (ManagerClient, RemoteUnknown, RemoteRejected, fingerprint, credential_context)


class EndpointManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name':'SIEM','category':'shared'})
        cls.tenant = Tenant.objects.create(code='management-alpha', name='Management Alpha', status='active')
        cls.other = Tenant.objects.create(code='management-beta', name='Management Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
        cls.user = get_user_model().objects.create_user('agent.manager')
        cls.reader = get_user_model().objects.create_user('agent.reader')
        cls.outsider = get_user_model().objects.create_user('agent.foreign')
        cls.second = get_user_model().objects.create_user('agent.second')
        for user, tenant in ((cls.user,cls.tenant),(cls.reader,cls.tenant),(cls.outsider,cls.other),(cls.second,cls.tenant)):
            OrganizationMembership.objects.create(user=user, tenant=tenant, is_default=True, is_org_admin=user!=cls.reader)
        cls.reader.user_permissions.add(Permission.objects.get(content_type__app_label='SL_SIEM', codename='view_endpoint'))
        cls.connection = WazuhConnection.objects.create(tenant=cls.tenant, enabled=True, dedicated=True,
            manager_url='https://manager.example.test', indexer_url='https://indexer.example.test', manager_user='read_service')
        cls.endpoint = Endpoint.objects.create(tenant=cls.tenant, is_synthetic=False, provider='wazuh',
            hostname='workstation', agent_id='001', operating_system='Linux', status='active')
        cls.group = EndpointGroup.objects.create(tenant=cls.tenant, is_synthetic=False, provider='wazuh', name='erp-afa-workstations')

    def setUp(self):
        cache.clear()
        self.client = APIClient(); self.client.force_authenticate(self.user)
        self.remote = Mock()
        self.remote.enroll_agent.return_value = ('002', 'fixture-enrollment-secret')
        self.context = Mock(__enter__=Mock(return_value=self.remote), __exit__=Mock(return_value=False))
        self.patch = patch('SL_SIEM.endpoint_management.manager_client', return_value=self.context)
        self.network = self.patch.start(); self.addCleanup(self.patch.stop)

    def api(self, method, route, data=None, source='wazuh'):
        cache.clear()  # exercise rights/idempotency independently of the user rate limit
        return getattr(self.client,method)('/api/siem/management/'+route+'?source='+source, data, format='json')

    def configure(self, **changes):
        data = {'username':'erp_management', 'password':'fixture-management-secret', 'enabled':True,
            'enrollment_enabled':True, 'group_prefix':'erp-afa-', 'agent_prefix':'erp-afa-', 'confirm_dedicated':True, **changes}
        return self.api('put','profile/',data)

    def action(self, action='create_group', **changes):
        target = {'create_group': {'group':'erp-afa-new'}, 'assign_group': {'group':self.group.name, 'endpoint_id':str(self.endpoint.pk)},
            'enroll_agent': {'name':'erp-afa-server','ip':'any'}}[action]
        return self.api('post','operations/',{'request_id':str(uuid.uuid4()), 'action':action,
            'confirm':True, 'note':'Approved fixture management request', **target, **changes})

    def test_profile_is_disabled_by_default_encrypted_bound_and_never_uses_reader(self):
        self.assertFalse(self.api('get','profile/').data['enabled'])
        self.assertEqual(self.action().status_code,400)
        self.network.assert_not_called()
        for username in ('read_service','admin','wazuh','root'):
            self.assertEqual(self.configure(username=username).status_code,400)
        self.assertEqual(self.configure().status_code,200)
        self.network.assert_not_called()
        profile = WazuhManagementProfile.objects.get(connection=self.connection)
        self.assertNotIn('fixture-management-secret', profile.password_encrypted)
        self.assertEqual(decrypt_credential(profile.password_encrypted, context=credential_context(self.connection)), 'fixture-management-secret')
        self.assertNotIn('password', self.api('get','profile/').data)
        self.assertEqual(profile.route_sha256, fingerprint(self.connection))
        WazuhConnection.objects.filter(pk=self.connection.pk).update(manager_url='https://other.example.test')
        self.assertEqual(self.action().status_code,400)
        self.network.assert_not_called()

    def test_group_create_confirms_empty_group_and_retries_never_resend(self):
        self.configure()
        request_id = str(uuid.uuid4())
        response = self.action(request_id=request_id)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.remote.create_group.call_count,1)
        group = EndpointGroup.objects.get(name='erp-afa-new',tenant=self.tenant)
        self.assertIsNotNone(group.manager_confirmed_at)
        groups = self.client.get('/api/siem/groups/?source=wazuh').data['results']
        self.assertIn(str(group.pk),[str(row['id']) for row in groups])
        replay = self.action(request_id=request_id)
        self.assertEqual(replay.status_code,200,replay.data)
        self.assertEqual(self.remote.create_group.call_count,1)
        self.assertEqual(self.action(request_id=request_id,group='erp-afa-other').status_code,400)

    def test_assign_is_additive_exact_scoped_and_inventory_remains_observed(self):
        self.configure()
        response = self.action('assign_group')
        self.assertEqual(response.status_code,200,response.data)
        self.remote.agent_matches.assert_called_once()
        self.remote.group_exists.assert_called_once_with(self.group.name)
        self.remote.assign_group.assert_called_once_with('001',self.group.name)
        self.assertFalse(self.endpoint.endpoint_groups.exists())  # not an observed snapshot yet
        self.assertEqual(self.action('assign_group',endpoint_id=str(uuid.uuid4())).status_code,400)
        self.assertEqual(self.action('assign_group',group='default').status_code,400)
        self.assertEqual(self.remote.assign_group.call_count,1)

    def test_enrollment_key_is_not_in_history_and_collected_once_by_author(self):
        self.configure()
        response = self.action('enroll_agent')
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['agent_id'],'002')
        identity = response.data['id']
        self.assertNotIn('fixture-enrollment-secret',json.dumps(response.data,default=str))
        self.assertNotIn('fixture-enrollment-secret',json.dumps(self.api('get','operations/').data,default=str))
        self.client.force_authenticate(self.second)
        self.assertEqual(self.api('post',f'operations/{identity}/key/',{'confirm_collect':True}).status_code,400)
        self.client.force_authenticate(self.user)
        result = self.api('post',f'operations/{identity}/key/',{'confirm_collect':True})
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data['key'],'fixture-enrollment-secret')
        self.assertIn('no-store',result['Cache-Control'])
        operation = WazuhManagementOperation.objects.get(pk=identity)
        self.assertEqual(operation.key_encrypted,'')
        self.assertIsNotNone(operation.key_collected_at)
        self.assertEqual(self.api('post',f'operations/{identity}/key/',{'confirm_collect':True}).status_code,400)
        self.assertFalse(Endpoint.objects.filter(agent_id='002').exists())

    def test_expired_keys_are_erased_and_live_permission_revocation_is_checked(self):
        self.configure()
        response = self.action('enroll_agent')
        identity = response.data['id']
        WazuhManagementOperation.objects.filter(pk=identity).update(key_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.api('post',f'operations/{identity}/key/',{'confirm_collect':True}).status_code,410)
        self.assertEqual(WazuhManagementOperation.objects.get(pk=identity).key_encrypted,'')
        def revoke():
            OrganizationMembership.objects.filter(user=self.user).update(is_org_admin=False)
        self.remote.login.side_effect = revoke
        result = self.action()
        self.assertEqual(result.status_code,409,result.data)
        self.remote.create_group.assert_not_called()

    def test_unknown_outcome_is_retained_and_not_retried(self):
        self.configure()
        self.remote.create_group.side_effect = RemoteUnknown('The remote result was lost.')
        request_id = str(uuid.uuid4())
        response = self.action(request_id=request_id)
        self.assertEqual((response.status_code,response.data['status']),(409,'unknown'))
        self.assertEqual(self.action(request_id=request_id).status_code,409)
        self.assertEqual(self.remote.create_group.call_count,1)
        self.assertFalse(EndpointGroup.objects.filter(name='erp-afa-new').exists())

    def test_permissions_source_prefixes_busy_and_foreign_request_ids(self):
        self.configure()
        for group in ('default','another-tenant','erp-afa-','../erp-afa-unsafe'):
            self.assertEqual(self.action(group=group).status_code,400)
        self.assertEqual(self.action('enroll_agent',name='foreign-agent').status_code,400)
        self.client.force_authenticate(self.reader)
        for action in ('create_group','assign_group','enroll_agent'):
            self.assertEqual(self.action(action).status_code,403)
        self.assertEqual(self.api('get','profile/').status_code,403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.api('post','operations/',{},source='simulation').status_code,400)
        op = WazuhManagementOperation.objects.create(connection=self.connection, actor=self.second,
            action='create_group',request_sha256='x'*64,lease_until=timezone.now()+timedelta(minutes=1))
        self.assertEqual(self.action().status_code,400)
        self.assertEqual(self.action(request_id=str(op.pk)).status_code,400)
        self.network.assert_not_called()


class ManagerClientTests(SimpleTestCase):
    def make_manager(self):
        client = object.__new__(ManagerClient)
        client.token = 'fixture-token'
        client.call = Mock()
        return client

    def test_create_group_supports_message_only_response_and_confirms_exact_name(self):
        client = self.make_manager()
        client.call.side_effect = [{'error':0,'message':"Group 'erp-afa-new' created."},
            {'error':0,'data':{'affected_items':[{'name':'erp-afa-new'}],'total_affected_items':1}}]
        client.create_group('erp-afa-new')
        self.assertEqual(client.call.call_args_list[0].args,('POST','/groups'))
        self.assertEqual(client.call.call_args_list[0].kwargs['json'],{'group_id':'erp-afa-new'})
        client.call.side_effect = [{'error':0},{'error':0,'data':{'affected_items':[],'total_affected_items':0}}]
        with self.assertRaises(RemoteUnknown): client.create_group('erp-afa-new')

    def test_assignment_never_replaces_existing_groups_or_targets_other_agents(self):
        client = self.make_manager()
        client.call.return_value = {'data':{'affected_items':['001'],'total_affected_items':1}}
        client.assign_group('001','erp-afa-linux')
        self.assertEqual(client.call.call_args.args,('PUT','/agents/001/group/erp-afa-linux'))
        self.assertEqual(client.call.call_args.kwargs['params'],{'force_single_group':'false'})
        client.call.return_value = {'data':{'affected_items':['002'],'total_affected_items':1}}
        with self.assertRaises(RemoteUnknown): client.assign_group('001','erp-afa-linux')

    def test_enrollment_key_identity_is_validated_and_force_options_are_absent(self):
        client = self.make_manager()
        key = base64.b64encode(b'002 erp-afa-host any '+b'a'*64).decode()
        client.call.return_value = {'data':{'id':'002','key':key},'error':0}
        self.assertEqual(client.enroll_agent('erp-afa-host','any'),('002',key))
        self.assertEqual(client.call.call_args.kwargs['json'],{'name':'erp-afa-host','ip':'any'})
        with self.assertRaises(RemoteUnknown): client.enroll_agent('erp-afa-other','any')

    def test_transport_keeps_tls_redirect_size_and_secret_boundaries(self):
        client = self.make_manager()
        client.url = 'https://manager.example.test'; client.verify = 'fixture-ca.pem'
        client.session = Mock()
        response = Mock(status_code=200)
        response.iter_content.return_value = [b'{"error":0}']
        client.session.request.return_value.__enter__ = Mock(return_value=response)
        client.session.request.return_value.__exit__ = Mock(return_value=False)
        result = client.request('GET','/groups')
        self.assertEqual(result,{'error':0})
        self.assertFalse(client.session.request.call_args.kwargs['allow_redirects'])
        self.assertEqual(client.session.request.call_args.kwargs['verify'],'fixture-ca.pem')
        response.status_code = 302
        with self.assertRaises(RemoteUnknown): client.request('GET','/groups')
        response.status_code = 403
        with self.assertRaises(RemoteRejected): client.request('GET','/groups')
        response.status_code = 200
        response.iter_content.return_value = [b'x'*262145]
        with self.assertRaises(RemoteUnknown): client.request('GET','/groups')
