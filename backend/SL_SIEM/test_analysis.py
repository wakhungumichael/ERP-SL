from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from pypdf import PdfReader
from Platform_Core.models import Tenant, ModuleDefinition, OrganizationMembership, TenantModuleActivation
from SL_SIEM.analysis import extract_analysis, project_events, backfill_analysis
from SL_SIEM.ingestion import normalize
from SL_SIEM.models import SecurityEvent, Endpoint, EventAnalysis, EventTechnique


class AnalysisExtractionTests(SimpleTestCase):
    def test_all_valid_techniques_survive_and_malformed_metadata_is_ignored(self):
        fact = extract_analysis({'rule': {'mitre': {'id': ['T1110', 'T1059.001', 'bad', 'T1110'],
            'technique': ['Passwords'], 'tactic': ['Credential Access', 'Credential Access', None]}}})
        self.assertEqual(set(fact['techniques']), {'T1110', 'T1059.001'})
        self.assertEqual(fact['tactics'], ['Credential Access'])
        self.assertEqual(extract_analysis({'syscheck': 'malformed', 'data': []})['fields']['fim_path'], '')

    def test_large_source_retains_projected_fim_sca_and_mitre_evidence(self):
        document = {'_index': 'wazuh-alerts-4.x-2026.12.11', '_id': 'bounded', '_source': {
            'timestamp': timezone.now().isoformat(), 'agent': {'id': '001', 'name': 'Endpoint'},
            'rule': {'id': '550', 'level': 7, 'groups': ['syscheck'], 'mitre': {'id': ['T1565.001']}},
            'syscheck': {'path': '/etc/test.conf', 'sha256_before': 'a'*64, 'sha256_after': 'b'*64},
            'full_log': 'x'*60000}}
        normalized = normalize(document, 'fixture')
        self.assertTrue(normalized['raw']['source_truncated'])
        self.assertEqual(normalized['analysis']['fields']['fim_path'], '/etc/test.conf')
        self.assertEqual(normalized['analysis']['fields']['details']['fim']['sha256_before'], 'a'*64)
        self.assertTrue(normalized['analysis']['fields']['details']['source_truncated'])


class AnalysisApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='analysis-alpha', name='Analysis Alpha', status='active')
        cls.other = Tenant.objects.create(code='analysis-beta', name='Analysis Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
        cls.user = get_user_model().objects.create_user(username='analysis.operator')
        OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, role='owner', is_default=True, is_org_admin=True)
        cls.endpoint = Endpoint.objects.create(tenant=cls.tenant, agent_id='001', hostname='analysis-host', provider='wazuh',
            operating_system='Linux', status='active', is_synthetic=False)

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def event(self, identity, source, category='security_alert', synthetic=False, tenant=None):
        tenant = tenant or self.tenant
        endpoint = self.endpoint if tenant == self.tenant else Endpoint.objects.create(tenant=tenant, agent_id=identity,
            hostname='foreign-secret-host', provider='wazuh', operating_system='Linux', status='active', is_synthetic=False)
        event = SecurityEvent.objects.create(tenant=tenant, endpoint=endpoint, provider='simulation' if synthetic else 'wazuh',
            source_id=identity, category=category, action=category, description='Observation '+identity,
            severity='high', is_synthetic=synthetic, raw={'source': source})
        project_events([event])
        return event

    def test_fim_search_filter_summary_detail_and_exports_share_scope(self):
        event = self.event('fim', {'syscheck': {'path': '=private-config', 'event': 'modified',
            'sha256_before': 'a'*64, 'sha256_after': 'b'*64, 'audit': {'user': {'name': 'operator'}}}}, 'file_integrity')
        self.event('fim-second', {'syscheck': {'path': '/etc/second', 'event': 'added'}}, 'file_integrity')
        self.event('foreign', {'syscheck': {'path': '/private/foreign'}}, 'file_integrity', tenant=self.other)
        self.event('synthetic', {'syscheck': {'path': '/simulation'}}, 'file_integrity', synthetic=True)
        with patch('requests.Session.request') as network:
            result = self.client.get('/api/siem/analysis/fim/?source=wazuh')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.data['count'], 2)
            self.assertEqual(result.data['summary']['endpoints'], 1)
            filtered = self.client.get('/api/siem/analysis/fim/?source=wazuh&search=private&fim_change=modified')
            self.assertEqual(filtered.data['count'], 1)
            self.assertEqual(filtered.data['results'][0]['id'], str(event.pk))
            detail = self.client.get(f'/api/siem/analysis/events/{event.pk}/?source=wazuh')
            self.assertEqual(detail.data['analysis']['fim']['user'], 'operator')
            self.assertEqual(detail.data['analysis']['fim']['sha256_after'], 'b'*64)
            csv = self.client.get('/api/siem/analysis/fim/?source=wazuh&search=private&download=csv')
            self.assertIn("'=private-config", csv.content.decode())
            self.assertNotIn('foreign', csv.content.decode())
            pdf = self.client.get('/api/siem/analysis/fim/?source=wazuh&search=private&download=pdf')
            text = ''.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
            self.assertIn('SECURITY REPORT', text)
            self.assertIn('File integrity changes', text)
            self.assertNotIn('foreign-secret-host', text)
            network.assert_not_called()

    def test_sca_reports_history_with_unknown_and_not_applicable_results(self):
        self.event('sca-1', {'data': {'sca': {'policy': 'CIS Linux', 'check': {'id': '101', 'title': 'SSH policy',
            'result': 'not applicable', 'remediation': 'Review vendor guidance.'}}}})
        self.event('sca-2', {'data': {'sca': {'policy': {'name': 'CIS Linux'}, 'check': {'id': '102', 'result': 'unexpected'}}}})
        result = self.client.get('/api/siem/analysis/sca/?source=wazuh&policy=CIS&sca_result=not_applicable')
        self.assertEqual(result.data['count'], 1)
        self.assertEqual(result.data['results'][0]['sca_check'], '101')
        self.assertEqual(result.data['summary']['distribution'], {'not_applicable': 1})
        self.assertEqual(self.client.get('/api/siem/analysis/sca/?source=wazuh&sca_result=unknown').data['count'], 1)

    def test_mitre_counts_all_ids_once_and_drills_into_second_technique(self):
        self.event('mitre', {'rule': {'mitre': {'id': ['T1110', 'T1059.001', 'T1110'],
            'technique': ['Brute Force', 'PowerShell', 'Brute Force'], 'tactic': ['Credential Access', 'Execution']}}})
        self.event('mitre-two', {'rule': {'mitre': {'id': ['T1110'], 'technique': ['Brute Force'], 'tactic': ['Credential Access']}}})
        self.event('unmapped', {})
        result = self.client.get('/api/siem/analysis/mitre/?source=wazuh')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data['count'], 2)
        self.assertEqual(result.data['summary']['mapped_events'], 2)
        self.assertEqual(result.data['summary']['unmapped_events'], 1)
        self.assertEqual(result.data['results'][0]['event_count'], 2)
        self.assertEqual(result.data['results'][0]['endpoint_count'], 1)
        second = self.client.get('/api/siem/analysis/mitre/?source=wazuh&technique=T1059.001&events=1')
        self.assertEqual(second.data['count'], 1)
        self.assertEqual(self.client.get('/api/siem/events/?source=wazuh&technique=T1059.001').data['count'], 1)
        self.assertEqual(self.client.get('/api/siem/analysis/mitre/?source=wazuh&search=PowerShell').data['count'], 2)

    def test_local_projection_backfill_is_idempotent_and_does_not_change_source(self):
        event = SecurityEvent.objects.create(tenant=self.tenant, endpoint=self.endpoint, provider='wazuh',
            source_id='old', category='file_integrity', action='change', severity='high', description='Retained source',
            is_synthetic=False, technique='T1565.001', raw={'source': {'syscheck': {'path': '/etc/old'}}})
        with patch('requests.Session.request') as network:
            self.assertEqual(backfill_analysis(self.tenant), 1)
            self.assertEqual(backfill_analysis(self.tenant), 0)
            network.assert_not_called()
        self.assertEqual(EventAnalysis.objects.get(event=event).fim_path, '/etc/old')
        self.assertEqual(EventTechnique.objects.filter(event=event).count(), 1)
        event.refresh_from_db()
        self.assertEqual(event.description, 'Retained source')

    def test_source_tenant_time_and_membership_are_enforced(self):
        event = self.event('foreign-detail', {'syscheck': {'path': '/secret'}}, 'file_integrity', tenant=self.other)
        self.assertEqual(self.client.get(f'/api/siem/analysis/events/{event.pk}/?source=wazuh').status_code, 404)
        self.assertEqual(self.client.get('/api/siem/analysis/fim/?source=wazuh&tenant_code=analysis-beta').status_code, 403)
        own = self.event('expired', {'syscheck': {'path': '/old'}}, 'file_integrity')
        SecurityEvent.objects.filter(pk=own.pk).update(timestamp=timezone.now()-timedelta(days=3))
        self.assertEqual(self.client.get('/api/siem/analysis/fim/?source=wazuh').data['count'], 0)
        self.assertEqual(self.client.get('/api/siem/analysis/fim/?source=wazuh&hours=168').data['count'], 1)
        OrganizationMembership.objects.filter(user=self.user).update(is_active=False)
        self.assertEqual(self.client.get('/api/siem/analysis/mitre/?source=wazuh').status_code, 403)
