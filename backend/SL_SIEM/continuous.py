"""Serialized, checkpointed polling. No work is started by an HTTP GET."""
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from .ingestion import ImportLimitExceeded, ImportUnavailable, sync_wazuh
from .inventory import sync_inventory
from .analysis import backfill_analysis
from .vulnerabilities import sync_vulnerabilities
from .sca import sync_sca
from .models import WazuhConnection, WazuhImportCheckpoint, WazuhSyncSchedule, WazuhWorkerLease


def automatic_status(tenant):
    schedule = WazuhSyncSchedule.objects.filter(tenant=tenant).first()
    lease = WazuhWorkerLease.objects.filter(pk=1).first()
    now = timezone.now()
    online = bool(lease and lease.lease_until and lease.lease_until > now
                  and lease.heartbeat_at and lease.heartbeat_at > now - timedelta(seconds=120))
    return {
        'enabled': bool(schedule and schedule.enabled), 'worker_online': online,
        'poll_seconds': schedule.poll_seconds if schedule else 15,
        'inventory_seconds': schedule.inventory_seconds if schedule else 300,
        'status': schedule.status if schedule else 'disabled',
        'message': schedule.message if schedule else 'Automatic ingestion is not enabled.',
        'last_success_at': schedule.last_success_at if schedule else None,
        'next_alert_at': schedule.next_alert_at if schedule else None,
        'failures': schedule.failures if schedule else 0,
    }


def configure_schedule(tenant, *, enabled, actor=None):
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True, enabled=True, dedicated=True).first()
    if enabled and not connection:
        raise ImportUnavailable('Save and enable a dedicated Wazuh connection first.')
    # Repeated enable requests must not reset a backoff or cause another poll.
    with transaction.atomic():
        schedule, _ = WazuhSyncSchedule.objects.get_or_create(tenant=tenant)
        if schedule.enabled != enabled:
            schedule.enabled = enabled
            schedule.status = 'waiting' if enabled else 'paused'
            schedule.message = 'Waiting for the background worker.' if enabled else 'Automatic ingestion is paused.'
            if enabled:
                schedule.next_alert_at = timezone.now()
                schedule.next_inventory_at = timezone.now()
                schedule.failures = 0
            schedule.save()
            log_business_event(event_group='siem', event_type='siem.wazuh.schedule', tenant=tenant,
                actor=actor, obj=connection, metadata={'enabled': enabled}, note=schedule.message)
    return automatic_status(tenant)


def claim_worker(token):
    now = timezone.now()
    lease, _ = WazuhWorkerLease.objects.get_or_create(pk=1)
    if (lease.run_token == token and lease.lease_until and lease.lease_until > now
            and lease.heartbeat_at and lease.heartbeat_at > now-timedelta(seconds=10)):
        return True
    return bool(WazuhWorkerLease.objects.filter(pk=1).filter(
        Q(run_token=token) | Q(lease_until__isnull=True) | Q(lease_until__lte=now)
    ).update(run_token=token, lease_until=now + timedelta(minutes=15), heartbeat_at=now))


def release_worker(token):
    WazuhWorkerLease.objects.filter(pk=1, run_token=token).update(run_token=None, lease_until=None)


def run_schedule(schedule):
    """Called only by the lease-owning worker; one bounded request per alert tick."""
    now = timezone.now()
    if not schedule.enabled or schedule.next_alert_at > now:
        return False
    tenant = schedule.tenant
    try:
        if not tenant.is_active or tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(tenant):
            raise ImportUnavailable('SIEM must be enabled for this active organization.')
        connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True, enabled=True).first()
        if not connection:
            raise ImportUnavailable('The active Wazuh connection is disabled or missing.')
        checkpoint = WazuhImportCheckpoint.objects.filter(tenant=tenant, source_namespace=connection.source_namespace).first()
        cursor = checkpoint.last_successful_end if checkpoint else None
        # First enable starts at the last minute. Later restarts retain the cursor,
        # including after long outages: catch up in small batches without skipping.
        target = now - timedelta(seconds=5)
        origin = cursor or schedule.initial_start_at - timedelta(seconds=65)
        end = min(origin + timedelta(seconds=max(1, min(30, schedule.window_seconds))), target)
        if end <= origin:
            return False
        result = sync_wazuh(tenant, start=origin - timedelta(seconds=30), end=end,
            maximum=max(1, min(2000, schedule.maximum)), checkpointed=True, expected_checkpoint=cursor, retry_attempts=1)
        finished = timezone.now()
        WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).update(
            failures=0, status='catching_up' if target-end > timedelta(seconds=30) else 'healthy',
            message=f"Last batch: {result['counts']['events_created']} new events. Checkpoint saved.",
            last_success_at=finished, next_alert_at=finished + timedelta(seconds=max(15, schedule.poll_seconds)),
            window_seconds=min(30, schedule.window_seconds + 1))
        # Inventory is substantially less frequent, after the alert request has
        # finished; neither screen refreshes nor browser tabs trigger these reads.
        if schedule.next_inventory_at <= finished and WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).exists():
            try:
                sync_inventory(tenant)
            except ImportUnavailable:
                WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).update(
                    next_inventory_at=timezone.now()+timedelta(seconds=max(300, schedule.inventory_seconds)),
                    message='Alert sync succeeded; inventory refresh failed and will retry later.')
            else:
                WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).update(
                    next_inventory_at=timezone.now()+timedelta(seconds=max(300, schedule.inventory_seconds)))
        # Long state reads must not continually widen the alert backlog. Once
        # alerts are close to current time, run at most one due endpoint feed.
        # Choose the oldest due feed so neither SCA nor vulnerabilities starves.
        due_feeds = []
        if connection.vulnerabilities_enabled and schedule.next_vulnerability_at <= timezone.now():
            due_feeds.append((schedule.next_vulnerability_at, 'next_vulnerability_at', sync_vulnerabilities))
        if connection.sca_enabled and schedule.next_sca_at <= timezone.now():
            due_feeds.append((schedule.next_sca_at, 'next_sca_at', sync_sca))
        if (due_feeds and timezone.now()-end <= timedelta(seconds=45)
                and WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).exists()):
            _, next_field, collect = min(due_feeds, key=lambda row: (row[0], row[1]))
            try:
                collect(tenant)
            except ImportUnavailable:
                delay = 300
            else:
                delay = 30
            WazuhSyncSchedule.objects.filter(pk=schedule.pk).update(**{next_field: timezone.now()+timedelta(seconds=delay)})
        backfill_analysis(tenant, batch_size=200)
        return True
    except ImportUnavailable as error:
        failures = min(schedule.failures + 1, 16)
        delay = max(min(300, 15 * 2 ** min(failures, 5)), error.retry_after)
        updates = dict(failures=failures, status='backoff', message=str(error)[:500],
            next_alert_at=timezone.now()+timedelta(seconds=delay))
        if isinstance(error, ImportLimitExceeded):
            updates['window_seconds'] = max(1, schedule.window_seconds // 2)
        WazuhSyncSchedule.objects.filter(pk=schedule.pk, enabled=True).update(**updates)
        return True


def worker_tick(token=None, tenant_code=None):
    """No concurrent worker requests, even if the dev stack is started twice."""
    token = token or uuid.uuid4()
    if not claim_worker(token):
        return 0
    schedules = WazuhSyncSchedule.objects.filter(enabled=True, next_alert_at__lte=timezone.now()).select_related('tenant')
    if tenant_code:
        schedules = schedules.filter(tenant__code=tenant_code)
    count = 0
    for schedule in schedules.order_by('next_alert_at', 'tenant_id'):
        if not claim_worker(token):
            break
        count += int(run_schedule(schedule))
    return count
