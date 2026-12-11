from datetime import timedelta
from unittest.mock import Mock, patch
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from Platform_Core.models import ModuleDefinition, OrganizationMembership, Tenant, TenantModuleActivation
from SL_SIEM.continuous import automatic_status, claim_worker, configure_schedule, release_worker, run_schedule, worker_tick
from SL_SIEM.ingestion import ImportLimitExceeded, ImportUnavailable, sync_wazuh
from SL_SIEM.models import SecurityEvent, WazuhConnection, WazuhImportCheckpoint, WazuhSyncSchedule, WazuhWorkerLease
from SL_SIEM.providers import SnapshotTooLarge


class ContinuousSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        module, _ = ModuleDefinition.objects.get_or_create(slug='siem', defaults={'name': 'SIEM', 'category': 'shared'})
        cls.tenant = Tenant.objects.create(code='continuous-alpha', name='Alpha', status='active')
        cls.other = Tenant.objects.create(code='continuous-beta', name='Beta', status='active')
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status='enabled')
            WazuhConnection.objects.create(tenant=tenant, enabled=True, dedicated=True,
                manager_url='https://manager.example.test', indexer_url='https://indexer.example.test',
                manager_user='reader', indexer_user='reader')
        cls.user = get_user_model().objects.create_user(username='continuous.operator')
        OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant, role='owner',
            is_default=True, is_org_admin=True)

    def setUp(self):
        cache.clear()
        self.connection = WazuhConnection.objects.get(tenant=self.tenant)
        self.schedule = WazuhSyncSchedule.objects.create(tenant=self.tenant, enabled=True)
        self.provider = Mock()
        self.provider.alert_snapshot.return_value = []
        self.provider_patch = patch('SL_SIEM.ingestion.WazuhProvider', return_value=self.provider)
        self.provider_patch.start()
        self.addCleanup(self.provider_patch.stop)
        self.inventory = patch('SL_SIEM.continuous.sync_inventory').start()
        self.addCleanup(patch.stopall)

    def due(self):
        WazuhSyncSchedule.objects.filter(pk=self.tenant.pk).update(next_alert_at=timezone.now()-timedelta(seconds=1))
        self.schedule.refresh_from_db()

    def checkpoint(self):
        return WazuhImportCheckpoint.objects.get(tenant=self.tenant, source_namespace=self.connection.source_namespace)

    def test_background_ticks_keep_cursor_overlap_cooldown_and_separate_inventory(self):
        token = uuid.uuid4()
        self.assertEqual(worker_tick(token), 1)
        first = self.provider.alert_snapshot.call_args.kwargs
        cursor = self.checkpoint().last_successful_end
        self.assertEqual(cursor, first['end'])
        self.assertLessEqual(first['end']-first['start'], timedelta(seconds=90))
        self.assertEqual(worker_tick(token), 0)
        self.provider.alert_snapshot.assert_called_once()
        self.inventory.assert_called_once_with(self.tenant)
        self.due()
        self.assertEqual(worker_tick(token), 1)
        second = self.provider.alert_snapshot.call_args.kwargs
        self.assertEqual(second['start'], cursor-timedelta(seconds=30))
        self.assertGreater(self.checkpoint().last_successful_end, cursor)
        self.inventory.assert_called_once()
        self.assertTrue(automatic_status(self.tenant)['worker_online'])
        release_worker(token)
        self.assertFalse(automatic_status(self.tenant)['worker_online'])

    def test_second_worker_cannot_issue_requests_until_owner_releases(self):
        first, second = uuid.uuid4(), uuid.uuid4()
        self.assertTrue(claim_worker(first))
        self.assertEqual(worker_tick(second), 0)
        self.provider.alert_snapshot.assert_not_called()
        release_worker(first)
        self.assertEqual(worker_tick(second), 1)

    def test_restart_retains_old_cursor_and_catches_up_without_skipping(self):
        cursor = timezone.now()-timedelta(days=2)
        WazuhImportCheckpoint.objects.create(tenant=self.tenant, source_namespace=self.connection.source_namespace,
            last_successful_end=cursor)
        run_schedule(self.schedule)
        request = self.provider.alert_snapshot.call_args.kwargs
        self.assertEqual(request['start'], cursor-timedelta(seconds=30))
        self.assertEqual(request['end'], cursor+timedelta(seconds=30))
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.status, 'catching_up')

    def test_failure_preserves_cursor_and_uses_exponential_backoff(self):
        run_schedule(self.schedule)
        cursor = self.checkpoint().last_successful_end
        self.provider.alert_snapshot.side_effect = ValueError('private-source-body')
        for expected in (30, 60, 120, 240, 300, 300):
            self.due()
            before = timezone.now()
            run_schedule(self.schedule)
            self.schedule.refresh_from_db()
            self.assertGreaterEqual((self.schedule.next_alert_at-before).total_seconds(), expected)
            self.assertLess((self.schedule.next_alert_at-before).total_seconds(), expected+3)
            self.assertEqual(self.checkpoint().last_successful_end, cursor)
            self.assertNotIn('private-source-body', self.schedule.message)
            self.assertEqual(self.schedule.status, 'backoff')

    def test_oversize_batch_shrinks_window_and_never_advances_checkpoint(self):
        self.provider.alert_snapshot.side_effect = SnapshotTooLarge('too large')
        run_schedule(self.schedule)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.window_seconds, 15)
        self.assertIsNone(self.checkpoint().last_successful_end)
        self.assertFalse(SecurityEvent.objects.exists())
        # Restart uses the same initial time, even before the first successful batch.
        first_start = self.provider.alert_snapshot.call_args.kwargs['start']
        self.due()
        run_schedule(self.schedule)
        self.assertEqual(self.provider.alert_snapshot.call_args.kwargs['start'], first_start)

    def test_stale_window_cannot_overwrite_a_newer_checkpoint(self):
        cursor = timezone.now()-timedelta(seconds=60)
        WazuhImportCheckpoint.objects.create(tenant=self.tenant, source_namespace=self.connection.source_namespace,
            last_successful_end=cursor)
        with self.assertRaisesMessage(ImportUnavailable, 'checkpoint changed'):
            sync_wazuh(self.tenant, start=cursor, end=cursor+timedelta(seconds=30),
                checkpointed=True, expected_checkpoint=cursor-timedelta(seconds=30))
        self.provider.alert_snapshot.assert_not_called()
        self.assertIsNone(self.checkpoint().lease_until)
        self.assertEqual(self.checkpoint().last_successful_end, cursor)

    def test_interrupted_read_releases_source_lease_without_moving_checkpoint(self):
        self.provider.alert_snapshot.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            run_schedule(self.schedule)
        self.assertIsNone(self.checkpoint().last_successful_end)
        self.assertIsNone(self.checkpoint().lease_until)

    def test_retry_after_is_respected_and_duplicate_enable_preserves_backoff(self):
        error = ImportUnavailable('Indexer busy')
        error.retry_after = 600
        with patch('SL_SIEM.continuous.sync_wazuh', side_effect=error):
            run_schedule(self.schedule)
        self.schedule.refresh_from_db()
        retry_at = self.schedule.next_alert_at
        self.assertGreaterEqual((retry_at-timezone.now()).total_seconds(), 599)
        configure_schedule(self.tenant, enabled=True)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.next_alert_at, retry_at)

    def test_paused_or_inactive_tenant_makes_no_provider_request(self):
        configure_schedule(self.tenant, enabled=False)
        self.schedule.refresh_from_db()
        self.assertFalse(run_schedule(self.schedule))
        self.tenant.is_active = False
        self.tenant.save(update_fields=['is_active'])
        self.schedule.enabled = True
        run_schedule(self.schedule)
        self.provider.alert_snapshot.assert_not_called()

    def test_inventory_failure_does_not_undo_alert_checkpoint_or_retry_inventory_each_tick(self):
        self.inventory.side_effect = ImportUnavailable('Manager busy')
        run_schedule(self.schedule)
        self.assertIsNotNone(self.checkpoint().last_successful_end)
        self.schedule.refresh_from_db()
        self.assertIn('inventory refresh failed', self.schedule.message)
        self.due()
        run_schedule(self.schedule)
        self.inventory.assert_called_once()

    def test_vulnerability_permission_failure_backs_off_without_stopping_alerts(self):
        self.connection.vulnerabilities_enabled = True
        self.connection.save(update_fields=['vulnerabilities_enabled'])
        with patch('SL_SIEM.continuous.sync_vulnerabilities', side_effect=ImportUnavailable('Vulnerability read denied')) as sync:
            run_schedule(self.schedule)
            self.schedule.refresh_from_db()
            self.assertIsNotNone(self.checkpoint().last_successful_end)
            self.assertEqual(self.schedule.failures, 0)
            self.assertGreater(self.schedule.next_vulnerability_at, timezone.now()+timedelta(seconds=290))
            self.due()
            run_schedule(self.schedule)
            sync.assert_called_once()

    def test_alert_backlog_defers_expensive_state_reads_and_feeds_alternate(self):
        self.connection.vulnerabilities_enabled = self.connection.sca_enabled = True
        self.connection.save(update_fields=['vulnerabilities_enabled', 'sca_enabled'])
        with patch('SL_SIEM.continuous.sync_vulnerabilities') as vulnerability, patch('SL_SIEM.continuous.sync_sca') as sca:
            # First near-current batch chooses only one feed; the older SCA
            # deadline takes the next available opportunity, not the same tick.
            run_schedule(self.schedule)
            self.assertEqual(vulnerability.call_count+sca.call_count, 1)
            self.due()
            run_schedule(self.schedule)
            self.assertEqual(vulnerability.call_count, 1)
            self.assertEqual(sca.call_count, 1)
            checkpoint = self.checkpoint()
            checkpoint.last_successful_end = timezone.now()-timedelta(minutes=10)
            checkpoint.save(update_fields=['last_successful_end'])
            WazuhSyncSchedule.objects.filter(pk=self.tenant.pk).update(next_vulnerability_at=timezone.now()-timedelta(seconds=1), next_sca_at=timezone.now()-timedelta(seconds=1))
            self.due(); run_schedule(self.schedule)
            self.assertEqual(vulnerability.call_count, 1)
            self.assertEqual(sca.call_count, 1)

    def test_http_status_does_not_fetch_wazuh_and_toggle_only_changes_selected_tenant(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get('/api/siem/connection/import/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['automatic']['enabled'])
        self.assertFalse(response.data['automatic']['worker_online'])
        self.provider.alert_snapshot.assert_not_called()
        response = client.post('/api/siem/connection/automatic/', {'enabled': False}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['enabled'])
        self.assertFalse(WazuhSyncSchedule.objects.filter(tenant=self.other).exists())
        response = client.post('/api/siem/connection/automatic/?tenant_code=continuous-beta', {'enabled': True}, format='json')
        self.assertEqual(response.status_code, 403)
        client.force_authenticate(None)
        self.assertIn(client.post('/api/siem/connection/automatic/', {'enabled': True}, format='json').status_code, (401, 403))
