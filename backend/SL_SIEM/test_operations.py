from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, OrganizationMembership, ModuleDefinition, TenantModuleActivation
from SL_SIEM.models import (Endpoint, SecurityEvent, EventAnalysis, DetectionRule, SecurityAlert, Incident,
    ThreatIndicator, ThreatMatch, BehaviorFinding, ResponsePlan, ResponseTask, TrainingAttempt)
from SL_SIEM.operations import analyze_behavior, correlate_indicators


class OperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name':'SIEM','category':'shared'})
        cls.tenant = Tenant.objects.create(code='ops-alpha',name='Operations Alpha',status='active')
        cls.other = Tenant.objects.create(code='ops-beta',name='Operations Beta',status='active')
        for tenant in (cls.tenant,cls.other):
            TenantModuleActivation.objects.create(tenant=tenant,module=module,status='enabled')
        cls.user=get_user_model().objects.create_user(username='ops.author')
        cls.approver=get_user_model().objects.create_user(username='ops.approver')
        cls.reader=get_user_model().objects.create_user(username='ops.reader')
        cls.outsider=get_user_model().objects.create_user(username='ops.outsider')
        for user,tenant in ((cls.user,cls.tenant),(cls.approver,cls.tenant),(cls.reader,cls.tenant),(cls.outsider,cls.other)):
            OrganizationMembership.objects.create(user=user,tenant=tenant,is_default=True,is_org_admin=user!=cls.reader)
        cls.endpoint=Endpoint.objects.create(tenant=cls.tenant,agent_id='001',hostname='ops-host',provider='wazuh',is_synthetic=False,operating_system='Linux',status='active')
        cls.training=Endpoint.objects.create(tenant=cls.tenant,agent_id='SIM-001',hostname='training-host',provider='simulation',is_synthetic=True,operating_system='Linux',status='active')
        cls.foreign=Endpoint.objects.create(tenant=cls.other,agent_id='001',hostname='foreign-host',provider='wazuh',is_synthetic=False,operating_system='Linux',status='active')
        cls.rule=DetectionRule.objects.create(tenant=cls.tenant,code='ops-test',name='Fixture',category='authentication_failure',severity='high',is_synthetic=False)
        cls.alert=SecurityAlert.objects.create(tenant=cls.tenant,endpoint=cls.endpoint,rule=cls.rule,title='Fixture investigation',severity='high',dedup_key='ops-alert',explanation='Fixture',is_synthetic=False)
        cls.incident=Incident.objects.create(tenant=cls.tenant,alert=cls.alert,title='Fixture investigation',severity='high',is_synthetic=False)

    def setUp(self):
        cache.clear(); self.client=APIClient(); self.client.force_authenticate(self.user)

    def api(self,method,path,data=None,source='wazuh'):
        return getattr(self.client,method)('/api/siem/'+path+'?source='+source,data,format='json')

    def event(self,identity,endpoint=None,**values):
        endpoint=endpoint or self.endpoint
        return SecurityEvent.objects.create(tenant=endpoint.tenant,endpoint=endpoint,provider=endpoint.provider,
            is_synthetic=endpoint.is_synthetic,source_id=identity,category=values.pop('category','authentication_success'),
            severity='high',description='Fixture',action='Fixture',**values)

    def test_exact_indicators_scope_expiry_hash_and_retry_preserve_reviews(self):
        for endpoint in (self.endpoint,self.training,self.foreign):
            event=self.event('ip-fixture',endpoint,source_ip='203.0.113.4')
            EventAnalysis.objects.create(event=event,is_fim=True,details={'fim':{'sha256_after':'a'*64}})
        for kind,value in (('ip','203.0.113.4'),('sha256','a'*64)):
            response=self.api('post','intelligence/indicators/',{'kind':kind,'value':value,'title':'Fixture IOC','provenance':'Approved fixture','confidence':'high'})
            self.assertEqual(response.status_code,201,response.data)
        expired=ThreatIndicator.objects.create(tenant=self.tenant,is_synthetic=False,kind='ip',value='203.0.113.5',title='Expired',provenance='Fixture',expires_at=timezone.now()-timedelta(seconds=1))
        result=correlate_indicators(self.tenant,synthetic=False,actor=self.user)
        self.assertEqual(result['new_matches'],2)
        self.assertEqual(ThreatMatch.objects.count(),2)
        self.assertTrue(all(row.event.endpoint_id==self.endpoint.pk for row in ThreatMatch.objects.all()))
        match=ThreatMatch.objects.first()
        response=self.api('patch',f'intelligence/matches/{match.pk}/',{'status':'false_positive','note':'Expected test activity'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(correlate_indicators(self.tenant,synthetic=False)['new_matches'],0)
        match.refresh_from_db(); self.assertEqual(match.status,'false_positive'); self.assertEqual(match.notes.count(),1)
        self.assertFalse(ThreatMatch.objects.filter(indicator=expired).exists())
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.api('patch',f'intelligence/matches/{match.pk}/',{'status':'triaged','note':'Foreign'}).status_code,404)

    def test_indicator_validation_and_required_provenance(self):
        for kind,value in (('ip','https://example.test'),('sha256','bad-hash')):
            response=self.api('post','intelligence/indicators/',{'kind':kind,'value':value,'title':'Invalid','provenance':'Fixture'})
            self.assertEqual(response.status_code,400)
        self.assertEqual(self.api('post','intelligence/indicators/',{'kind':'ip','value':'203.0.113.4','title':'Missing provenance'}).status_code,400)

    def test_behavior_comparison_is_explainable_deduplicated_and_source_scoped(self):
        now=timezone.now().replace(minute=30,second=0,microsecond=0)
        end=now.replace(minute=0); start=end-timedelta(hours=1)
        for index in range(24):
            self.event('baseline-'+str(index),username='fixture-user',source_ip='203.0.113.1',timestamp=start-timedelta(days=1+index%4,hours=index))
        for index in range(12):
            self.event('failure-'+str(index),username='fixture-user',source_ip='203.0.113.2',timestamp=start+timedelta(minutes=index+1),category='authentication_failure')
        self.event('novel-success',username='fixture-user',source_ip='203.0.113.2',timestamp=start+timedelta(minutes=25))
        self.event('thin-baseline',username='new-user',source_ip='203.0.113.3',timestamp=start+timedelta(minutes=26))
        result=analyze_behavior(self.tenant,synthetic=False,now=now)
        self.assertEqual(result['new_findings'],2)
        self.assertEqual(result['insufficient_baseline'],1)
        self.assertEqual(analyze_behavior(self.tenant,synthetic=False,now=now)['new_findings'],0)
        self.assertEqual(analyze_behavior(self.tenant,synthetic=True,now=now)['new_findings'],0)
        finding=BehaviorFinding.objects.first()
        self.assertIn('no AI',finding.evidence['method'])
        self.assertIn('limitations',finding.evidence)
        response=self.api('patch',f'hunting/behavior/{finding.pk}/',{'status':'benign','note':'Reviewed change window'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(finding.notes.count(),1)

    def create_plan(self):
        response=self.api('post','response/plans/',{'incident_id':str(self.incident.pk),'template':'authentication','note':'Plan the investigation'})
        self.assertEqual(response.status_code,201,response.data)
        return ResponsePlan.objects.get(pk=response.data['id'])

    def test_response_requires_second_person_approval_ordered_evidence_and_preserves_notes(self):
        plan=self.create_plan()
        first=plan.tasks.first()
        response=self.api('patch',f'response/plans/{plan.pk}/',{'action':'task','task_id':str(first.pk),'status':'completed','evidence':'Unapproved','note':'Attempt'})
        self.assertEqual(response.status_code,400)
        for task in plan.tasks.all():
            response=self.api('patch',f'response/plans/{plan.pk}/',{'action':'task','task_id':str(task.pk),'owner':self.user.pk,'due_date':str(timezone.localdate()+timedelta(days=1)),'note':'Assignment approved for review'})
            self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(self.api('patch',f'response/plans/{plan.pk}/',{'action':'approve','note':'Self approval'}).status_code,400)
        self.client.force_authenticate(self.approver)
        response=self.api('patch',f'response/plans/{plan.pk}/',{'action':'approve','note':'Independent review complete'})
        self.assertEqual(response.status_code,200,response.data)
        second=plan.tasks.all()[1]
        self.assertEqual(self.api('patch',f'response/plans/{plan.pk}/',{'action':'task','task_id':str(second.pk),'status':'completed','evidence':'Out of order','note':'Attempt'}).status_code,400)
        for task in plan.tasks.all():
            response=self.api('patch',f'response/plans/{plan.pk}/',{'action':'task','task_id':str(task.pk),'status':'completed','evidence':'Approved change and fresh source verification reference.','note':'Step verified'})
            self.assertEqual(response.status_code,200,response.data)
        plan.refresh_from_db(); self.assertEqual(plan.status,'completed'); self.assertEqual(plan.notes.count(),8)
        self.assertTrue(all(task.completion_evidence for task in plan.tasks.all()))

    def test_response_foreign_owner_and_source_ids_rejected(self):
        plan=self.create_plan(); task=plan.tasks.first()
        self.assertEqual(self.api('patch',f'response/plans/{plan.pk}/',{'action':'task','task_id':str(task.pk),'owner':self.outsider.pk,'note':'Foreign owner'}).status_code,400)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.api('patch',f'response/plans/{plan.pk}/',{'action':'cancel','note':'Foreign'}).status_code,404)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.api('patch',f'response/plans/{plan.pk}/',{'action':'cancel','note':'Wrong source'},source='simulation').status_code,404)

    def test_training_scores_are_server_calculated_and_participant_private(self):
        response=self.api('get','training/assessments/')
        self.assertEqual(response.status_code,200,response.data)
        self.assertNotIn('answer',response.data['assessments'][0]['questions'][0])
        data={'scenario':'authentication','version':1,'answers':{'evidence':1,'scope':0,'response':2,'closure':1},'earned':0,'passed':False}
        response=self.api('post','training/assessments/',data)
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['earned'],4); self.assertTrue(response.data['passed'])
        attempt=TrainingAttempt.objects.get(); self.assertTrue(attempt.is_synthetic)
        self.reader.user_permissions.add(Permission.objects.get(content_type__app_label='SL_SIEM',codename='view_trainingattempt'))
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.api('get','training/assessments/').data['count'],0)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.api('get','training/assessments/').data['count'],0)

    def test_notification_preferences_are_personal_and_source_isolated(self):
        self.assertEqual(self.api('get','notifications/').data['count'],1)
        response=self.api('patch','notifications/',{'enabled':False,'minimum_severity':'critical'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(response.data['preferences']['enabled'])
        self.assertTrue(self.api('get','notifications/',source='simulation').data['preferences']['enabled'])
        self.client.force_authenticate(self.approver)
        self.assertTrue(self.api('get','notifications/').data['preferences']['enabled'])

    def test_read_only_role_cannot_analyze_review_or_execute_workflows(self):
        codes=['view_securityevent','view_threatindicator','view_threatmatch','view_behaviorfinding','view_responseplan','view_incident','view_trainingattempt','view_securityalert']
        self.reader.user_permissions.set(Permission.objects.filter(content_type__app_label='SL_SIEM',codename__in=codes))
        self.client.force_authenticate(self.reader)
        for route,body in [('intelligence/correlate/',{}),('hunting/behavior/',{}),('response/plans/',{}),('training/assessments/',{})]:
            response=self.api('post',route,body)
            self.assertEqual(response.status_code,403,(route,response.data))
        self.assertEqual(self.api('patch','notifications/',{'enabled':False}).status_code,403)

    def test_navigation_exact_sections_and_item_ids_preserved(self):
        from SL_SIEM.provisioning import configure_navigation, MENU
        from Platform_Core.models import WorkspaceMenuItem, WorkspaceMenuSection
        configure_navigation()
        before=dict(WorkspaceMenuItem.objects.filter(key__startswith='siem-').values_list('key','pk'))
        configure_navigation()
        self.assertEqual(before,dict(WorkspaceMenuItem.objects.filter(key__startswith='siem-').values_list('key','pk')))
        sections=WorkspaceMenuSection.objects.filter(module__slug='siem',is_active=True).order_by('sort_order')
        self.assertEqual(list(sections.values_list('title',flat=True)),[row[1] for row in MENU])
        for section,entry in zip(sections,MENU):
            self.assertEqual(list(section.items.filter(is_active=True).order_by('sort_order').values_list('title',flat=True)),[row[1] for row in entry[3]])

    def test_operations_report_templates_use_isolated_local_records(self):
        from types import SimpleNamespace
        from SL_SIEM.report_engine import compile_report
        for template in ('behavior', 'intelligence', 'response', 'training'):
            report = SimpleNamespace(tenant=self.tenant,is_synthetic=False,template=template,period_days=7,filters={},name='Operations review')
            payload = compile_report(report,self.user)
            self.assertEqual(payload['organization']['code'],self.tenant.code)
            self.assertTrue(payload['metrics'])
            self.assertTrue(payload['sections'])
            self.assertNotIn('foreign-host',str(payload))

    def assigned_plan(self):
        plan = self.create_plan()
        for task in plan.tasks.all():
            task.owner = self.user
            task.due_date = timezone.localdate() + timedelta(days=1)
            task.save()
        return plan

    def submit_plan(self, plan, reviewer=None):
        result = self.api('patch', f'response/plans/{plan.pk}/', {'action': 'submit',
            'reviewer': (reviewer or self.approver).pk, 'note': 'Review this assigned response plan.'})
        self.assertEqual(result.status_code, 200, result.data)
        return plan.approval_requests.get(status='pending')

    def workflow_action(self, approval, decision='approve', comment='Independent review completed.'):
        return self.client.post(f'/api/platform/workflows/inbox/{approval.inbox_item_id}/action/',
            {'decision': decision, 'comment': comment}, format='json')

    def test_shared_response_workflow_assignment_snapshot_and_independent_approval(self):
        from Platform_Core.models import SystemNotification
        plan = self.assigned_plan()
        approval = self.submit_plan(plan)
        self.submit_plan(plan)  # retry does not create another request or notification
        self.assertEqual(plan.approval_requests.count(), 1)
        self.assertEqual(SystemNotification.objects.filter(source_type='workflow_inbox', source_id=approval.inbox_item_id).count(), 1)
        self.assertEqual(approval.snapshot['source'], 'wazuh')
        self.assertEqual(len(approval.snapshot['steps']), 3)
        self.assertEqual(self.workflow_action(approval).status_code, 403)
        self.client.force_authenticate(self.approver)
        inbox = self.client.get('/api/platform/workflows/inbox/')
        self.assertEqual(inbox.status_code, 200, inbox.data)
        self.assertIn(approval.inbox_item_id, [row['id'] for row in inbox.data['data']['results']])
        subject = self.client.get(f'/api/platform/workflows/inbox/{approval.inbox_item_id}/subject/')
        self.assertEqual(subject.status_code, 200, subject.data)
        self.assertIn('Step 1', subject.data['data']['subject']['fields'])
        self.assertEqual(self.workflow_action(approval, comment='').status_code, 400)
        result = self.workflow_action(approval)
        self.assertEqual(result.status_code, 200, result.data)
        plan.refresh_from_db(); approval.refresh_from_db()
        self.assertEqual((plan.status, plan.approved_by_id, approval.status), ('approved', self.approver.pk, 'approved'))
        self.assertTrue(plan.notes.filter(action='workflow_approved', author=self.approver).exists())
        self.assertEqual(self.workflow_action(approval).status_code, 400)

    def test_response_submission_freezes_steps_withdraws_and_resubmits_without_losing_history(self):
        plan = self.assigned_plan(); approval = self.submit_plan(plan); task = plan.tasks.first()
        for body in ({'action': 'task', 'task_id': str(task.pk), 'due_date': str(timezone.localdate())},
                {'action': 'cancel'}, {'action': 'approve'}):
            response = self.api('patch', f'response/plans/{plan.pk}/', {**body, 'note': 'Attempted pending edit'})
            self.assertEqual(response.status_code, 400, response.data)
        result = self.api('patch', f'response/plans/{plan.pk}/', {'action': 'withdraw', 'note': 'Revise planned responsibility.'})
        self.assertEqual(result.status_code, 200, result.data)
        approval.refresh_from_db(); approval.inbox_item.refresh_from_db()
        self.assertEqual((approval.status, approval.inbox_item.status), ('withdrawn', 'cancelled'))
        self.assertEqual(self.api('patch', f'response/plans/{plan.pk}/', {'action': 'approve', 'note': 'Bypass inbox'}).status_code, 400)
        replacement = self.submit_plan(plan)
        self.assertNotEqual(replacement.pk, approval.pk)
        self.assertEqual(plan.approval_requests.count(), 2)
        self.client.force_authenticate(self.approver)
        result = self.workflow_action(replacement, 'reject', 'Please revise the evidence reference.')
        self.assertEqual(result.status_code, 200, result.data)
        replacement.refresh_from_db(); plan.refresh_from_db()
        self.assertEqual((replacement.status, plan.status), ('rejected', 'draft'))
        self.assertTrue(plan.notes.filter(action='workflow_rejected').exists())

    def test_response_workflow_rejects_stale_snapshot_and_revoked_permissions(self):
        plan = self.assigned_plan(); approval = self.submit_plan(plan)
        ResponseTask.objects.filter(plan=plan, position=1).update(title='Changed outside the submitted snapshot')
        self.client.force_authenticate(self.approver)
        self.assertEqual(self.workflow_action(approval).status_code, 400)
        self.assertEqual(self.workflow_action(approval, 'reject').status_code, 200)
        self.client.force_authenticate(self.user)
        approval = self.submit_plan(plan)
        OrganizationMembership.objects.filter(user=self.approver).update(is_org_admin=False)
        self.approver.user_permissions.set(Permission.objects.filter(content_type__app_label='SL_SIEM',
            codename__in=['view_responseplan', 'view_incident', 'approve_responseplan']))
        self.client.force_authenticate(self.approver)
        self.assertEqual(self.workflow_action(approval).status_code, 403)
        self.approver.user_permissions.add(Permission.objects.get(content_type__app_label='Platform_Core', codename='approve_workflow'))
        self.assertEqual(self.workflow_action(approval).status_code, 200)

    def test_response_workflow_boundaries_and_generic_forward_bypass(self):
        plan = self.assigned_plan()
        for reviewer in (self.user, self.outsider, self.reader):
            result = self.api('patch', f'response/plans/{plan.pk}/', {'action':'submit', 'reviewer': reviewer.pk, 'note':'Invalid reviewer'})
            self.assertEqual(result.status_code, 400, result.data)
        approval = self.submit_plan(plan)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.workflow_action(approval).status_code, 403)
        self.assertEqual(self.client.get(f'/api/platform/workflows/inbox/{approval.inbox_item_id}/subject/').status_code, 403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.api('get', f'response/plans/{plan.pk}/', source='simulation').status_code, 404)
        forged = self.client.post('/api/platform/workflows/forward/', {'module_slug':'siem',
            'entity_type':'siem_response_approval', 'entity_id':approval.pk}, format='json')
        self.assertEqual(forged.status_code, 400, forged.data)
        TenantModuleActivation.objects.filter(tenant=self.tenant, module__slug='siem').update(status='disabled')
        self.client.force_authenticate(self.approver)
        self.assertEqual(self.workflow_action(approval).status_code, 403)
