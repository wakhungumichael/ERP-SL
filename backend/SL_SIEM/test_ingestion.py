import copy
from datetime import timedelta
from io import BytesIO
from unittest.mock import Mock, patch
import requests
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection as database_connection
from django.utils import timezone
from pypdf import PdfReader
from io import StringIO
from rest_framework.test import APIClient

from Platform_Core.models import ModuleDefinition, OrganizationMembership, Tenant, TenantModuleActivation
from SL_SIEM.ingestion import ImportUnavailable, cancel_wazuh_import, normalize, sync_wazuh
from SL_SIEM.models import (
    DetectionRule,
    Endpoint,
    Incident,
    SecurityAlert,
    SecurityEvent,
    WazuhConnection,
    WazuhImportCheckpoint,
    WazuhImportState,
)
from SL_SIEM.providers import WazuhProvider


def document(identity='alert-1'):
    return {'_index': 'wazuh-alerts-4.x-2026.12.06', '_id': identity, '_source': {
        'timestamp': (timezone.now()-timedelta(seconds=30)).isoformat(), 'agent': {'id': '001', 'name': 'AFA-APP-01', 'ip': 'any'},
        'rule': {'id': '5710', 'level': 10, 'description': 'SSH authentication failed',
            'groups': ['sshd', 'authentication_failed'], 'mitre': {'id': ['T1110']}},
        'data': {'srcip': '198.51.100.5', 'srcuser': 'investigate.user'}, 'full_log': 'Fixture endpoint observation'}}


class WazuhImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SL SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='live-alpha', name='Alpha', status='active')
        cls.other = Tenant.objects.create(code='live-beta', name='Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
            WazuhConnection.objects.create(tenant=tenant, enabled=True, dedicated=True,
                manager_url='https://localhost:15500', indexer_url='https://localhost:19200',
                manager_user='reader', indexer_user='reader')
        cls.user = get_user_model().objects.create_user(username='live.operator')
        OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, role='owner',
            is_default=True, is_org_admin=True)

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.provider = Mock()
        self.provider.alert_snapshot.return_value = [document()]
        self.patch = patch('SL_SIEM.ingestion.WazuhProvider', return_value=self.provider)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_real_records_are_deduplicated_and_investigation_decisions_survive_reimport(self):
        result = sync_wazuh(self.tenant, actor=self.user)
        self.assertEqual(result['counts']['events_created'], 1)
        event = SecurityEvent.objects.get(tenant=self.tenant)
        self.assertFalse(event.is_synthetic)
        self.assertEqual(event.provider, 'wazuh')
        self.assertEqual(event.category, 'authentication_failure')
        self.assertEqual(event.technique, 'T1110')
        self.assertEqual(event.severity, 'high')
        endpoint = event.endpoint
        self.assertIsNone(endpoint.ip_address)
        self.assertEqual(endpoint.status, 'unknown')
        alert = SecurityAlert.objects.get(tenant=self.tenant)
        alert.status = 'dismissed'
        alert.save()
        again = sync_wazuh(self.tenant)
        self.assertEqual(again['counts']['events_created'], 0)
        self.assertEqual(again['counts']['duplicates'], 1)
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'dismissed')
        self.assertEqual(alert.evidence.count(), 1)
        self.assertFalse(SecurityEvent.objects.filter(tenant=self.other).exists())
        sync_wazuh(self.other)
        self.assertEqual(SecurityEvent.objects.filter(tenant=self.other).count(), 1)
        self.assertNotEqual(event.pk, SecurityEvent.objects.get(tenant=self.other).pk)

    def test_invalid_snapshot_creates_no_records_and_records_a_sanitized_failure(self):
        invalid = document('bad')
        invalid['_source']['rule']['level'] = 100
        invalid['_source']['full_log'] = 'private-event-content'
        self.provider.alert_snapshot.return_value = [document(), invalid]
        with self.assertRaises(ImportUnavailable) as error:
            sync_wazuh(self.tenant)
        self.assertNotIn('private-event-content', str(error.exception))
        self.assertFalse(SecurityEvent.objects.exists())
        self.assertFalse(Endpoint.objects.exists())
        self.assertEqual(WazuhImportState.objects.get(connection__tenant=self.tenant).status, 'failed')
        self.provider.close.assert_called_once()

    def test_millisecond_index_boundaries_preserve_exact_source_times(self):
        end = (timezone.now()-timedelta(minutes=1)).replace(microsecond=808562)
        start = end-timedelta(minutes=1)
        lower, upper = document('lower-bound'), document('upper-bound')
        lower_time = start.replace(microsecond=808000)
        upper_time = end.replace(microsecond=808999)
        lower['_source']['timestamp'] = lower_time.isoformat()
        upper['_source']['timestamp'] = upper_time.isoformat()
        self.provider.alert_snapshot.return_value = [lower, upper]
        result = sync_wazuh(self.tenant, start=start, end=end)
        self.assertEqual(result['counts']['events_created'], 2)
        self.assertEqual(set(SecurityEvent.objects.values_list('timestamp', flat=True)), {lower_time, upper_time})
        self.assertEqual(self.provider.alert_snapshot.call_args.kwargs['start'], start)
        self.assertEqual(self.provider.alert_snapshot.call_args.kwargs['end'], end)

    def test_alerts_outside_indexed_millisecond_buckets_are_rejected(self):
        end = (timezone.now()-timedelta(minutes=1)).replace(microsecond=808562)
        start = end-timedelta(minutes=1)
        for observed in (start.replace(microsecond=807999), end.replace(microsecond=809000)):
            with self.subTest(observed=observed):
                invalid = document('outside-bound')
                invalid['_source']['timestamp'] = observed.isoformat()
                self.provider.alert_snapshot.return_value = [invalid]
                with self.assertRaises(ImportUnavailable):
                    sync_wazuh(self.tenant, start=start, end=end)
                self.assertFalse(SecurityEvent.objects.exists())

    def test_large_batch_storage_is_bounded_and_replay_preserves_decisions(self):
        self.provider.alert_snapshot.return_value = [document(f'batch-{number}') for number in range(200)]
        with CaptureQueriesContext(database_connection) as queries:
            result = sync_wazuh(self.tenant)
        self.assertEqual(result['counts']['events_created'], 200)
        self.assertEqual(result['counts']['alerts_created'], 200)
        self.assertEqual(result['counts']['endpoints_seen'], 1)
        self.assertLess(len(queries), 100, 'Batch storage must avoid per-event database round trips.')
        alert = SecurityAlert.objects.filter(tenant=self.tenant).first()
        alert.status = 'investigating'
        alert.save(update_fields=['status'])
        with CaptureQueriesContext(database_connection) as queries:
            replay = sync_wazuh(self.tenant)
        self.assertLess(len(queries), 50)
        self.assertEqual(replay['counts']['duplicates'], 200)
        alert.refresh_from_db()
        self.assertEqual(alert.status, 'investigating')
        self.assertEqual(alert.evidence.count(), 1)

    def test_query_rejection_and_permission_denial_have_distinct_safe_messages(self):
        for status, explanation in ((400, 'query format'), (403, 'read permissions')):
            with self.subTest(status=status):
                self.provider.alert_snapshot.side_effect = requests.HTTPError('private-source-content',
                    response=Mock(status_code=status))
                with self.assertRaises(ImportUnavailable) as error:
                    sync_wazuh(self.tenant)
                self.assertIn(explanation, str(error.exception))
                self.assertNotIn('private-source-content', str(error.exception))
                if status == 400:
                    self.assertNotIn('permissions', str(error.exception))
                self.assertFalse(SecurityEvent.objects.exists())

    def test_running_job_and_concurrent_settings_changes_do_not_import(self):
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        state = WazuhImportState.objects.create(connection=connection, status='running', lease_until=timezone.now()+timedelta(minutes=1))
        with self.assertRaisesRegex(ImportUnavailable, 'already running'):
            sync_wazuh(self.tenant)
        self.provider.alert_snapshot.assert_not_called()
        state.lease_until = timezone.now()-timedelta(seconds=1)
        state.save()
        def changed(**kwargs):
            WazuhConnection.objects.filter(pk=connection.pk).update(updated_at=timezone.now()+timedelta(seconds=1))
            return [document()]
        self.provider.alert_snapshot.side_effect = changed
        with self.assertRaisesRegex(ImportUnavailable, 'settings or import ownership changed'):
            sync_wazuh(self.tenant)
        self.assertFalse(SecurityEvent.objects.exists())

    def test_import_uses_active_profile_and_deduplicates_when_switching_routes(self):
        first = WazuhConnection.objects.get(tenant=self.tenant)
        second = WazuhConnection.objects.create(tenant=self.tenant, name="Same Wazuh via Docker",
            deployment_type="same_host", is_active=False, enabled=True, dedicated=True,
            source_namespace=first.source_namespace,
            manager_url="https://single-node-wazuh.manager-1:55000",
            indexer_url="https://single-node-wazuh.indexer-1:9200")
        initial = sync_wazuh(self.tenant)
        self.assertEqual(initial["counts"]["events_created"], 1)
        first.is_active = False
        first.save(update_fields=["is_active"])
        second.is_active = True
        second.save(update_fields=["is_active"])
        switched = sync_wazuh(self.tenant)
        self.assertEqual(switched["counts"]["events_created"], 0)
        self.assertEqual(switched["counts"]["duplicates"], 1)
        self.assertEqual(SecurityEvent.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(WazuhImportState.objects.get(connection=second).status, "success")

    def test_incremental_import_replays_overlap_and_advances_checkpoint_after_commit(self):
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        previous_end = timezone.now() - timedelta(minutes=10)
        checkpoint = WazuhImportCheckpoint.objects.create(
            tenant=self.tenant,
            source_namespace=connection.source_namespace,
            last_successful_end=previous_end,
        )
        self.provider.alert_snapshot.return_value = [document()]
        result = sync_wazuh(
            self.tenant,
            incremental=True,
            minutes=60,
            overlap_minutes=5,
            retry_attempts=1,
        )
        checkpoint.refresh_from_db()
        self.assertEqual(result["status"], "success")
        self.assertEqual(checkpoint.last_successful_end, result["window_end"])
        call = self.provider.alert_snapshot.call_args.kwargs
        self.assertEqual(call["start"], previous_end - timedelta(minutes=5))
        self.assertGreater(call["end"], previous_end)

    def test_incremental_import_refuses_a_gap_larger_than_its_safe_window(self):
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        WazuhImportCheckpoint.objects.create(
            tenant=self.tenant,
            source_namespace=connection.source_namespace,
            last_successful_end=timezone.now() - timedelta(days=2),
        )
        with self.assertRaisesRegex(ImportUnavailable, "Run a bounded backfill"):
            sync_wazuh(self.tenant, incremental=True, minutes=60)
        self.provider.alert_snapshot.assert_not_called()

    def test_import_lease_is_shared_across_profiles_for_the_same_wazuh_source(self):
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        WazuhConnection.objects.create(
            tenant=self.tenant,
            name='Alternate route',
            deployment_type='same_host',
            is_active=False,
            source_namespace=connection.source_namespace,
            manager_url='https://manager.example.test',
            indexer_url='https://indexer.example.test',
            manager_user='reader',
            indexer_user='reader',
        )
        WazuhImportCheckpoint.objects.create(
            tenant=self.tenant,
            source_namespace=connection.source_namespace,
            run_token=uuid.uuid4(),
            lease_until=timezone.now() + timedelta(minutes=5),
        )
        with self.assertRaisesRegex(ImportUnavailable, 'already running for this Wazuh source'):
            sync_wazuh(self.tenant)
        self.provider.alert_snapshot.assert_not_called()

    @patch("SL_SIEM.ingestion.time.sleep")
    def test_transient_snapshot_failure_retries_and_records_attempt_count(self, sleep):
        self.provider.alert_snapshot.side_effect = [
            requests.Timeout(),
            [document()],
        ]
        result = sync_wazuh(self.tenant, retry_attempts=2)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(self.provider.alert_snapshot.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_cancel_request_stops_records_from_being_committed(self):
        def request_cancel(**kwargs):
            self.assertTrue(cancel_wazuh_import(self.tenant)["ok"])
            return [document()]

        self.provider.alert_snapshot.side_effect = request_cancel
        with self.assertRaisesRegex(ImportUnavailable, "cancelled before records were committed"):
            sync_wazuh(self.tenant)
        self.assertFalse(SecurityEvent.objects.exists())
        self.assertEqual(
            WazuhImportState.objects.get(connection__tenant=self.tenant).status,
            "cancelled",
        )

    def test_live_and_synthetic_queries_and_reports_never_mix(self):
        sync_wazuh(self.tenant)
        self.assertEqual(self.client.get('/api/siem/events/').data['count'], 0)
        live = self.client.get('/api/siem/events/?source=wazuh')
        self.assertEqual(live.status_code, 200, live.data)
        self.assertEqual(live.data['count'], 1)
        self.assertFalse(live.data['results'][0]['is_synthetic'])
        self.assertEqual(self.client.get('/api/siem/dashboard/?source=wazuh').data['metrics']['events'], 1)
        csv = self.client.get('/api/siem/events/export/?source=wazuh')
        self.assertIn(b'FALSE', csv.content)
        self.assertNotIn(b'TRUE', csv.content)
        pdf = self.client.get('/api/siem/events/export/?source=wazuh&download=pdf')
        content = '\n'.join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        self.assertIn('SECURITY REPORT', content)
        self.assertNotIn('SIMULATION REPORT', content)
        self.assertEqual(self.client.get('/api/siem/events/?source=arbitrary').status_code, 400)

    def test_imported_alert_can_be_investigated_and_resolved_through_erp(self):
        sync_wazuh(self.tenant)
        alert = SecurityAlert.objects.get(tenant=self.tenant)
        created = self.client.post('/api/siem/incidents/?source=wazuh', {'alert_id': str(alert.pk)}, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        self.assertFalse(created.data['is_synthetic'])
        for status in ('triage', 'under_investigation', 'containment', 'eradication', 'recovery', 'resolved'):
            result = self.client.patch('/api/siem/incidents/' + created.data['id'] + '/?source=wazuh',
                {'status': status, 'note': 'Analyst documented evidence and ' + status}, format='json')
            self.assertEqual(result.status_code, 200, result.data)
        incident = Incident.objects.get(pk=created.data['id'])
        self.assertEqual(incident.status, 'resolved')
        self.assertEqual(incident.notes.count(), 7)
        self.assertFalse(self.client.get('/api/siem/incidents/').data['results'])
        self.assertEqual(self.client.get('/api/siem/incidents/?source=wazuh').data['count'], 1)

    def test_api_requires_confirmation_and_import_permission(self):
        result = self.client.post('/api/siem/connection/import/', {'confirm_import': False}, format='json')
        self.assertEqual(result.status_code, 400)
        self.provider.alert_snapshot.assert_not_called()
        result = self.client.post('/api/siem/connection/import/', {'confirm_import': True}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data['counts']['events_created'], 1)
        self.assertEqual(result.data['attempts'], 1)
        cache.clear()
        self.assertEqual(self.client.post('/api/siem/connection/import/cancel/').status_code, 409)
        member = get_user_model().objects.create_user(username='live.reader')
        OrganizationMembership.objects.create(user=member, tenant=self.tenant, is_default=True)
        self.client.force_authenticate(member)
        self.assertEqual(self.client.post('/api/siem/connection/import/', {'confirm_import': True}, format='json').status_code, 403)


class BoundedSnapshotTests(SimpleTestCase):
    def provider(self):
        provider = object.__new__(WazuhProvider)
        provider.indexer_url, provider.index_pattern = 'https://indexer.example.test', 'wazuh-alerts-4.x-*'
        provider.indexer_auth = ('reader', 'fixture-secret')
        provider._request = Mock()
        return provider

    def test_complete_window_needs_only_one_index_search_and_no_scroll_permission(self):
        provider = self.provider()
        def indexer_contract(method, url, **kwargs):
            if 'scroll' in kwargs.get('params', {}) or url.endswith('/_search/scroll'):
                raise PermissionError('The index reader has no cluster-level scroll permission')
            return {'hits': {'total': {'value': 1, 'relation': 'eq'}, 'hits': [document()]}}
        provider._bounded_json = Mock(side_effect=indexer_contract)
        now = timezone.now()
        self.assertEqual(len(provider.alert_snapshot(start=now-timedelta(minutes=1), end=now)), 1)
        provider._bounded_json.assert_called_once()
        provider._request.assert_not_called()

    def test_over_limit_or_incomplete_search_is_rejected(self):
        for result in [{'hits': {'total': {'value': 2, 'relation': 'eq'}, 'hits': [document(), document('2')]}},
                {'_shards': {'failed': 1}, 'hits': {'hits': []}},
                {'timed_out': True, 'hits': {'hits': []}},
                {'terminated_early': True, 'hits': {'hits': []}},
                {'hits': {'total': {'value': 1, 'relation': 'gte'}, 'hits': [document()]}},
                {'hits': {'total': {'value': 1, 'relation': 'eq'}, 'hits': []}},
                {'hits': {'hits': [document()]}}]:
            provider = self.provider()
            provider._bounded_json = Mock(return_value=result)
            now = timezone.now()
            with self.assertRaises(ValueError): provider.alert_snapshot(start=now-timedelta(minutes=1), end=now, maximum=1)
            provider._bounded_json.assert_called_once()
            provider._request.assert_not_called()

    def test_counted_empty_window_is_complete(self):
        provider = self.provider()
        provider._bounded_json = Mock(return_value={'hits': {'total': {'value': 0, 'relation': 'eq'}, 'hits': []}})
        now = timezone.now()
        self.assertEqual(provider.alert_snapshot(start=now-timedelta(minutes=1), end=now), [])

    def test_source_identity_and_truncation_are_explicit(self):
        source = document()
        first = normalize(source, 'connection-a', 'stable-source')
        alternate_route = normalize(source, 'connection-b', 'stable-source')
        self.assertEqual(first['source_id'], alternate_route['source_id'])
        self.assertNotEqual(first['raw']['connection_id'], alternate_route['raw']['connection_id'])
        source['_source']['full_log'] = 'x' * 70000
        value = normalize(source, 'connection-a')
        self.assertTrue(value['raw']['source_truncated'])
        self.assertLessEqual(len(value['raw']['source']['full_log']), 16000)


class WazuhRetentionTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(code='retention-test', name='Retention', status='active')
        endpoint = Endpoint.objects.create(
            tenant=self.tenant,
            provider='wazuh',
            agent_id='retention-agent',
            hostname='retention-host',
            operating_system='Not collected',
            status='unknown',
            is_synthetic=False,
        )
        old = timezone.now() - timedelta(days=500)
        self.orphan = SecurityEvent.objects.create(
            tenant=self.tenant,
            provider='wazuh',
            source_id='old-orphan',
            endpoint=endpoint,
            timestamp=old,
            category='security_alert',
            action='security_alert',
            description='Old unalerted observation',
            severity='low',
            is_synthetic=False,
        )
        linked = SecurityEvent.objects.create(
            tenant=self.tenant,
            provider='wazuh',
            source_id='old-linked',
            endpoint=endpoint,
            timestamp=old,
            category='security_alert',
            action='security_alert',
            description='Old alert evidence',
            severity='low',
            is_synthetic=False,
        )
        rule = DetectionRule.objects.create(
            tenant=self.tenant,
            code='WAZUH-retention',
            name='Retention rule',
            category='security_alert',
            severity='low',
            is_synthetic=False,
        )
        alert = SecurityAlert.objects.create(
            tenant=self.tenant,
            rule=rule,
            endpoint=endpoint,
            title='Retained evidence',
            severity='low',
            dedup_key='retention-linked-alert',
            is_synthetic=False,
        )
        alert.evidence.add(linked)
        self.linked = linked

    def test_retention_defaults_to_preview_and_preserves_alert_evidence(self):
        preview = StringIO()
        call_command(
            'purge_siem_wazuh',
            tenant_code=self.tenant.code,
            days=365,
            stdout=preview,
        )
        self.assertIn('1 unalerted Wazuh observations', preview.getvalue())
        self.assertTrue(SecurityEvent.objects.filter(pk=self.orphan.pk).exists())
        output = StringIO()
        call_command(
            'purge_siem_wazuh',
            tenant_code=self.tenant.code,
            days=365,
            apply=True,
            stdout=output,
        )
        self.assertFalse(SecurityEvent.objects.filter(pk=self.orphan.pk).exists())
        self.assertTrue(SecurityEvent.objects.filter(pk=self.linked.pk).exists())
