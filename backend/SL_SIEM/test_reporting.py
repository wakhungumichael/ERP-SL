import csv
import io
from datetime import datetime, timedelta, timezone as utc
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission, Group
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase
from django.utils import timezone
from openpyxl import load_workbook
from pypdf import PdfReader
from rest_framework.test import APIClient
from Platform_Core.models import Tenant, ModuleDefinition, TenantModuleActivation, OrganizationMembership
from SL_SIEM.models import (Endpoint, SecurityEvent, EventAnalysis, EventTechnique, DetectionRule, SecurityAlert,
    Incident, WazuhConnection, VulnerabilityFinding, SecurityControl, SecurityReport, SecurityReportRun,
    SecurityReportSchedule, SecurityControlNote)
from SL_SIEM.report_engine import TEMPLATES, ReportError, compile_report, finish_run
from SL_SIEM.report_documents import report_pdf, report_xlsx, report_csv
from SL_SIEM.report_schedules import next_due, report_worker_tick, membership_permits


class ReportingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='report-alpha', name='Report Alpha', status='active')
        cls.other = Tenant.objects.create(code='report-beta', name='Report Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
        cls.user = get_user_model().objects.create_user(username='report.owner')
        cls.reader = get_user_model().objects.create_user(username='report.reader')
        cls.outsider = get_user_model().objects.create_user(username='report.foreign')
        cls.membership = OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, is_org_admin=True, is_default=True)
        OrganizationMembership.objects.create(user=cls.reader, tenant=cls.tenant, is_default=True)
        OrganizationMembership.objects.create(user=cls.outsider, tenant=cls.other, is_org_admin=True, is_default=True)
        cls.connection = WazuhConnection.objects.create(tenant=cls.tenant,
            manager_url='https://manager.example.test', indexer_url='https://indexer.example.test')
        cls.endpoint = Endpoint.objects.create(tenant=cls.tenant, agent_id='001', hostname='report-host',
            operating_system='Linux', provider='wazuh', is_synthetic=False, status='active')
        cls.foreign = Endpoint.objects.create(tenant=cls.other, agent_id='002', hostname='foreign-host',
            operating_system='Linux', provider='wazuh', is_synthetic=False, status='active')
        cls.training = Endpoint.objects.create(tenant=cls.tenant, agent_id='sim-001', hostname='training-host',
            operating_system='Linux', provider='simulation', is_synthetic=True, status='active')
        for index, endpoint in enumerate((cls.endpoint, cls.foreign, cls.training)):
            event = SecurityEvent.objects.create(tenant=endpoint.tenant, endpoint=endpoint, source_id=f'event-{index}',
                provider=endpoint.provider, is_synthetic=endpoint.is_synthetic, category='authentication',
                action='failed', description='Evidence fixture', severity='high', timestamp=timezone.now()-timedelta(hours=1))
            EventAnalysis.objects.create(event=event, is_fim=True, fim_path='/etc/example', fim_change='modified',
                is_sca=True, sca_result='failed', sca_policy='Fixture policy', sca_title='Fixture check')
            EventTechnique.objects.create(event=event, code='T1110', name='Brute force')
        SecurityEvent.objects.create(tenant=cls.tenant, endpoint=cls.endpoint, source_id='previous', provider='wazuh',
            is_synthetic=False, category='authentication', action='failed', description='Prior fixture', severity='high',
            timestamp=timezone.now()-timedelta(days=8))
        rule = DetectionRule.objects.create(tenant=cls.tenant, code='test-report', name='Fixture', category='authentication', severity='high', is_synthetic=False)
        alert = SecurityAlert.objects.create(tenant=cls.tenant, endpoint=cls.endpoint, rule=rule,
            title='Priority fixture', severity='high', explanation='Fixture', dedup_key='report-fixture', is_synthetic=False)
        Incident.objects.create(tenant=cls.tenant, alert=alert, title='Investigation fixture', severity='high', is_synthetic=False)
        cls.finding = VulnerabilityFinding.objects.create(tenant=cls.tenant, endpoint=cls.endpoint,
            reference='CVE-2026-12345', software='Fixture package', severity='critical', is_synthetic=False,
            provider='wazuh', source_namespace=cls.connection.source_namespace, source_id='fixture-finding',
            due_date=timezone.localdate()-timedelta(days=1))
        SecurityControl.objects.create(tenant=cls.tenant, code='CTRL-1', title='Review access', is_synthetic=False,
            status='gap', review_due=timezone.localdate()-timedelta(days=1))

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def config(self, template='executive', **extra):
        return {'name': 'Security review', 'template': template, 'source': 'wazuh', 'period_days': 7, 'filters': {}, **extra}

    def report(self, template='executive', **extra):
        values = self.config(template, **extra)
        values.pop('source')
        return SecurityReport.objects.create(tenant=self.tenant, created_by=self.user, is_synthetic=False, **values)

    def request(self, method, route, data=None, **query):
        params = '&'.join(f'{key}={value}' for key, value in {'source': 'wazuh', **query}.items())
        return getattr(self.client, method)('/api/siem/'+route+'?'+params, data, format='json')

    def grant_reader(self, *permissions):
        self.reader.user_permissions.set(Permission.objects.filter(content_type__app_label='SL_SIEM', codename__in=permissions))
        self.reader = get_user_model().objects.get(pk=self.reader.pk)
        self.client.force_authenticate(self.reader)

    def test_all_templates_compile_locally_with_explicit_coverage(self):
        with patch('SL_SIEM.providers.WazuhProvider', side_effect=AssertionError('Reports must use local data')):
            for key in TEMPLATES:
                with self.subTest(template=key):
                    response = self.request('post', 'reports/preview/', self.config(key))
                    self.assertEqual(response.status_code, 200, response.data)
                    self.assertEqual(response.data['organization']['code'], self.tenant.code)
                    self.assertIn('inventory_endpoints', response.data['coverage'])
                    self.assertNotIn('foreign-host', str(response.data))
                    self.assertNotIn('training-host', str(response.data))
                cache.clear()

    def test_window_scope_and_current_counts_are_correct(self):
        payload = compile_report(self.report(), self.user)
        metrics = {row['key']: row for row in payload['metrics']}
        self.assertEqual((metrics['events']['value'], metrics['events']['previous']), (1, 1))
        for key in ('open_findings', 'critical_findings', 'overdue', 'unassigned', 'endpoints'):
            self.assertEqual(metrics[key]['value'], 1)
        scoped = compile_report(self.report(filters={'agent_id': 'missing'}), self.user)
        self.assertTrue(all(row['value'] == 0 for row in scoped['metrics']))
        with self.assertRaises(ReportError):
            compile_report(self.report('governance', filters={'group': 'example'}), self.user)

    def test_archived_facts_are_immutable_and_reviews_append(self):
        response = self.request('post', 'reports/runs/', self.config())
        self.assertEqual(response.status_code, 201, response.data)
        run = SecurityReportRun.objects.get(pk=response.data['id'])
        original, digest = run.payload, run.digest
        self.finding.status = 'resolved'
        self.finding.save(update_fields=['status'])
        finish_run(run, self.report(), self.user)
        run.refresh_from_db()
        self.assertEqual((run.payload, run.digest), (original, digest))
        for decision in ('changes_requested', 'reviewed'):
            review = self.request('post', f'reports/runs/{run.pk}/', {'decision': decision, 'note': 'Evidence reviewed.'})
            self.assertEqual(review.status_code, 201, review.data)
        self.assertEqual(run.reviews.count(), 2)
        self.assertEqual(run.digest, digest)

    def test_downloads_and_spreadsheet_injection_guard(self):
        report = self.report('inventory', name='=SUM(1,2) <review>')
        payload = compile_report(report, self.user)
        payload['organization']['name'] = '=HYPERLINK("bad")'
        payload['sections'][0]['rows'].append([' +CMD', 1])
        pdf = report_pdf(payload, 'a'*64)
        text = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
        self.assertIn('HYPERLINK', text)
        self.assertIn('SECURITY OBSERVATIONS', text.upper())
        self.assertNotIn('WAZUH', text.upper())
        book = load_workbook(io.BytesIO(report_xlsx(payload, 'a'*64)))
        for sheet in book:
            self.assertTrue(all(cell.data_type != 'f' for row in sheet for cell in row))
        rows = list(csv.reader(io.StringIO(report_csv(payload, 'a'*64))))
        self.assertTrue(rows[1][0].startswith("'="))
        with self.assertRaises(ValueError):
            report_csv(payload, '', 'not-a-section')
        run = finish_run(SecurityReportRun.objects.create(tenant=self.tenant, title=report.name, template='inventory',
            created_by=self.user, is_synthetic=False), report, self.user)
        for format in ('pdf', 'xlsx', 'csv'):
            response = self.request('get', f'reports/runs/{run.pk}/', download=format)
            self.assertEqual(response.status_code, 200)
            self.assertGreater(len(response.content), 100)

    def test_old_archive_labels_render_neutrally_without_changing_archived_facts(self):
        import copy
        payload = compile_report(self.report('inventory'), self.user)
        payload['summary'] = ['Imported Wazuh observations require review.']
        payload['limitations'] = ['Full source evidence remains in Wazuh.']
        original = copy.deepcopy(payload)
        text = '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(report_pdf(payload, 'b'*64))).pages)
        self.assertNotIn('wazuh', text.lower())
        self.assertIn('SECURITY DATA', text.upper())
        book = load_workbook(io.BytesIO(report_xlsx(payload, 'b'*64)))
        information = dict(book['Report information'].values)
        self.assertEqual(information['Source'], 'Security data')
        self.assertNotIn('wazuh', str(information).lower())
        rows = list(csv.reader(io.StringIO(report_csv(payload, 'b'*64))))
        self.assertEqual(rows[1][1], 'Security data')
        self.assertEqual(payload, original)

    def test_private_shared_source_and_tenant_isolation(self):
        report = self.report('inventory')
        self.grant_reader('view_securityreport', 'view_endpoint')
        response = self.request('get', 'reports/definitions/')
        self.assertEqual(response.data['count'], 0)
        report.shared = True
        report.save(update_fields=['shared'])
        self.assertEqual(self.request('get', 'reports/definitions/').data['count'], 1)
        self.assertEqual(self.request('get', 'reports/definitions/', source='simulation').data['count'], 0)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.request('get', 'reports/definitions/').data['count'], 0)
        self.assertEqual(self.request('patch', f'reports/definitions/{report.pk}/', {'name': 'cross tenant'}).status_code, 404)

    def test_role_filtered_catalog_and_write_denials(self):
        self.grant_reader('view_securityreport', 'view_endpoint')
        response = self.request('get', 'reports/catalog/')
        self.assertEqual([item['key'] for item in response.data['templates']], ['inventory'])
        for route in ('reports/runs/', 'reports/definitions/', 'reports/schedules/'):
            self.assertEqual(self.request('post', route, self.config('inventory')).status_code, 403)
        self.assertEqual(self.request('post', 'reports/preview/', self.config()).status_code, 403)

    def test_download_and_sharing_are_separately_assignable(self):
        self.grant_reader('view_securityreport', 'view_endpoint', 'add_securityreport', 'add_securityreportrun', 'view_securityreportrun')
        response = self.request('post', 'reports/definitions/', self.config('inventory', shared=True))
        self.assertEqual(response.status_code, 403)
        run = self.request('post', 'reports/runs/', self.config('inventory'))
        self.assertEqual(run.status_code, 201, run.data)
        self.assertEqual(self.request('get', f'reports/runs/{run.data["id"]}/', download='xlsx').status_code, 403)

    def test_reporting_permissions_are_in_shared_role_catalogue(self):
        response = self.client.get('/api/platform/permissions/?content_type__app_label=SL_SIEM')
        self.assertEqual(response.status_code, 200, response.data)
        permissions = response.data.get('results', []) if isinstance(response.data, dict) else response.data
        codes = {item['codename'] for item in permissions}
        for codename in ('view_securityreport', 'add_securityreport', 'export_securityreport', 'share_securityreport',
                'add_securityreportschedule', 'add_securityreportreview', 'change_securitycontrol'):
            self.assertIn(codename, codes)

    def test_admin_navigation_lists_reports_and_limited_roles_stay_scoped(self):
        from SL_SIEM.provisioning import configure_navigation
        from Platform_Core.platform import build_workspace_navigation
        configure_navigation()
        self.user.groups.add(Group.objects.create(name=f'tenant:{self.tenant.pk}:empty-admin-menu-role'))
        payload = build_workspace_navigation(user=self.user, tenant=self.tenant)
        paths = {item['route_path'] for section in payload['sections'] for item in section['items']}
        self.assertIn('/siem/reports', paths)
        self.assertIn('/siem/governance', paths)
        payload = build_workspace_navigation(user=self.reader, tenant=self.tenant)
        self.assertFalse(any(item['route_path'] == '/siem/reports' for section in payload['sections'] for item in section['items']))

    def test_active_schedule_limit_applies_when_resuming(self):
        report = self.report('inventory')
        for index in range(20):
            SecurityReportSchedule.objects.create(tenant=self.tenant, report=report, membership=self.membership,
                is_synthetic=False, next_run_at=timezone.now()+timedelta(days=1))
        paused = SecurityReportSchedule.objects.create(tenant=self.tenant, report=report, membership=self.membership,
            is_synthetic=False, enabled=False, next_run_at=timezone.now()+timedelta(days=1))
        response = self.request('patch', f'reports/schedules/{paused.pk}/', {'enabled': True})
        self.assertEqual(response.status_code, 400, response.data)

    def test_archived_download_rechecks_underlying_permissions(self):
        report = self.report('vulnerabilities', shared=True)
        run = finish_run(SecurityReportRun.objects.create(tenant=self.tenant, title=report.name, template=report.template,
            shared=True, created_by=self.user, is_synthetic=False), report, self.user)
        self.grant_reader('view_securityreport', 'view_securityreportrun', 'view_endpoint', 'view_vulnerabilityfinding', 'export_securityreport')
        self.assertEqual(self.request('get', f'reports/runs/{run.pk}/', download='pdf').status_code, 200)
        self.grant_reader('view_securityreport', 'view_securityreportrun', 'view_endpoint', 'export_securityreport')
        self.assertEqual(self.request('get', f'reports/runs/{run.pk}/', download='pdf').status_code, 403)

    def test_control_validation_owner_and_review_history(self):
        data = {'code': 'CTRL-2', 'title': 'Assess access', 'status': 'effective', 'note': 'Initial review'}
        self.assertEqual(self.request('post', 'governance/controls/', data).status_code, 400)
        data.update(owner=self.outsider.pk, evidence='Review complete')
        self.assertEqual(self.request('post', 'governance/controls/', data).status_code, 400)
        data['owner'] = self.user.pk
        response = self.request('post', 'governance/controls/', data)
        self.assertEqual(response.status_code, 201, response.data)
        pk = response.data['id']
        response = self.request('patch', f'governance/controls/{pk}/', {'status': 'gap', 'note': 'Gap found'})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(SecurityControlNote.objects.filter(control_id=pk).count(), 2)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.request('get', f'governance/controls/{pk}/').status_code, 404)

    def due_schedule(self):
        report = self.report('inventory')
        return SecurityReportSchedule.objects.create(tenant=self.tenant, report=report, membership=self.membership,
            is_synthetic=False, next_run_at=timezone.now()-timedelta(days=4))

    def test_scheduled_snapshot_coalesces_missed_slots_and_deduplicates(self):
        schedule = self.due_schedule()
        original_slot = schedule.next_run_at
        self.assertEqual(report_worker_tick(), 1)
        run = SecurityReportRun.objects.get(schedule=schedule)
        self.assertEqual(run.status, 'ready')
        schedule.refresh_from_db()
        self.assertGreater(schedule.next_run_at, timezone.now())
        self.assertIsNone(schedule.lease_until)
        SecurityReportSchedule.objects.filter(pk=schedule.pk).update(next_run_at=original_slot)
        report_worker_tick()
        self.assertEqual(SecurityReportRun.objects.filter(schedule=schedule).count(), 1)

    def test_active_lease_prevents_duplicate_work_and_revoked_owner_pauses(self):
        schedule = self.due_schedule()
        SecurityReportSchedule.objects.filter(pk=schedule.pk).update(lease_until=timezone.now()+timedelta(minutes=1))
        self.assertEqual(report_worker_tick(), 0)
        self.assertFalse(SecurityReportRun.objects.exists())
        self.membership.is_active = False
        self.membership.save(update_fields=['is_active'])
        SecurityReportSchedule.objects.filter(pk=schedule.pk).update(lease_until=None)
        self.assertEqual(report_worker_tick(), 1)
        schedule.refresh_from_db()
        self.assertFalse(schedule.enabled)
        self.assertFalse(SecurityReportRun.objects.exists())

    def test_scheduler_uses_saved_membership_not_browser_default(self):
        schedule = self.due_schedule()
        OrganizationMembership.objects.filter(pk=self.membership.pk).update(is_default=False)
        OrganizationMembership.objects.create(user=self.user, tenant=self.other, is_default=True)
        self.assertTrue(membership_permits(self.membership, 'view_securityreport'))
        report_worker_tick()
        run = SecurityReportRun.objects.get(schedule=schedule)
        self.assertEqual(run.tenant_id, self.tenant.pk)
        self.assertEqual(run.payload['organization']['code'], self.tenant.code)

    def test_compilation_failure_never_publishes_partial_facts(self):
        report = self.report()
        run = SecurityReportRun.objects.create(tenant=self.tenant, title=report.name, template=report.template,
            is_synthetic=False, created_by=self.user)
        with patch('SL_SIEM.report_engine.compile_report', side_effect=ValueError('private details')):
            with self.assertRaises(ReportError):
                finish_run(run, report, self.user)
        run.refresh_from_db()
        self.assertEqual(run.status, 'failed')
        self.assertEqual(run.payload, {})
        self.assertNotIn('private details', run.message)


class ReportCalendarTests(SimpleTestCase):
    def test_local_hour_and_daily_weekly_monthly_boundaries(self):
        after = datetime(2026, 12, 11, 6, tzinfo=utc.utc)  # Friday 09:00 Nairobi
        common = {'timezone_name': 'Africa/Nairobi', 'hour': 8, 'after': after}
        self.assertEqual(next_due(cadence='daily', **common), datetime(2026, 12, 12, 5, tzinfo=utc.utc))
        self.assertEqual(next_due(cadence='weekly', weekday=0, **common), datetime(2026, 12, 14, 5, tzinfo=utc.utc))
        self.assertEqual(next_due(cadence='monthly', monthday=1, **common), datetime(2027, 1, 1, 5, tzinfo=utc.utc))
        with self.assertRaises(ReportError):
            next_due(cadence='daily', timezone_name='Invalid/Zone', hour=8)
