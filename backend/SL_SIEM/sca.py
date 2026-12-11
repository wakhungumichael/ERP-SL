"""Bounded current SCA snapshots. Partial or changing source reads are never published."""
import uuid
from datetime import timedelta
import requests
from django.db import transaction
from django.db.models import F, Q, Case, When, DateTimeField
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from .analysis import scalar
from .ingestion import ImportUnavailable
from .inventory import timestamp
from .models import Endpoint, WazuhConnection, ScaPolicy, ScaCheck, ScaSyncState
from .providers import WazuhProvider


def next_endpoint(tenant):
    return Endpoint.objects.filter(tenant=tenant, provider='wazuh', is_synthetic=False, inventory_present=True).exclude(agent_id='000').filter(
        Q(sca_sync__isnull=True) | Q(sca_sync__next_attempt_at__lte=timezone.now())).exclude(
            sca_sync__lease_until__gt=timezone.now()).order_by(F('sca_sync__last_attempt_at').asc(nulls_first=True), 'agent_id').first()


def sync_sca(tenant, *, endpoint=None, actor=None):
    if not tenant.is_active or tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(tenant):
        raise ImportUnavailable('SIEM must be enabled for this active organization.')
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True, enabled=True, sca_enabled=True).first()
    if connection is None:
        raise ImportUnavailable('Verify the dedicated SCA reader scope and enable SCA snapshots first.')
    endpoint = endpoint or next_endpoint(tenant)
    if endpoint is None:
        return {'ok': True, 'counts': {}, 'message': 'No endpoint is due for a configuration assessment snapshot.'}
    if endpoint.tenant_id != tenant.pk or endpoint.is_synthetic or endpoint.provider != 'wazuh' or endpoint.agent_id == '000':
        raise ImportUnavailable('Choose a Wazuh endpoint in this organization.')
    token, now = uuid.uuid4(), timezone.now()
    state, _ = ScaSyncState.objects.get_or_create(endpoint=endpoint)
    if not ScaSyncState.objects.filter(pk=state.pk).filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now)).update(
            run_token=token, lease_until=now+timedelta(minutes=3), last_attempt_at=now, status='running',
            synced_at=Case(When(source_namespace=connection.source_namespace, then=F('synced_at')), default=None, output_field=DateTimeField()),
            source_namespace=connection.source_namespace):
        raise ImportUnavailable('An SCA snapshot is already running for this endpoint.')
    try:
        with WazuhProvider(tenant, connection=connection) as provider:
            snapshot = provider.sca_snapshot(agent_id=endpoint.agent_id)
        policies, checks, seen = [], [], set()
        finished = timezone.now()
        for item in snapshot:
            source = item['policy']
            identity = source['policy_id']
            if identity in seen:
                raise ValueError('Duplicate SCA policy.')
            seen.add(identity)
            score = source.get('score')
            if score is not None and (type(score) not in (int, float) or not 0 <= score <= 100):
                raise ValueError('Invalid SCA policy score.')
            policy = ScaPolicy(tenant=tenant, endpoint=endpoint, is_synthetic=False,
                source_namespace=connection.source_namespace, policy_id=identity, name=scalar(source.get('name')),
                description=scalar(source.get('description'), 8000), passed=source['pass'], failed=source['fail'],
                invalid=source['invalid'], total_checks=source['total_checks'], score=score,
                start_scan=timestamp(source.get('start_scan')), end_scan=timestamp(source['end_scan']),
                hash_file=scalar(source['hash_file'], 128), references=scalar(source.get('references'), 4000), synced_at=finished)
            policies.append(policy)
            for row in item['checks']:
                result = row['result'].replace(' ', '_')
                if result not in ('passed', 'failed', 'not_applicable'):
                    raise ValueError('Unknown SCA result.')
                checks.append(ScaCheck(policy=policy, check_id=str(row['id']), title=scalar(row.get('title'), 500), result=result,
                    **{field: scalar(row.get(field), 8000) for field in ('description', 'rationale', 'remediation', 'reason', 'references')},
                    compliance=row.get('compliance', []) if isinstance(row.get('compliance', []), list) else []))
        with transaction.atomic():
            current = WazuhConnection.objects.select_for_update().get(pk=connection.pk)
            state = ScaSyncState.objects.select_for_update().get(pk=endpoint.pk)
            if (not current.is_active or not current.enabled or not current.sca_enabled
                    or current.updated_at != connection.updated_at or state.run_token != token):
                raise ImportUnavailable('The source connection changed. Existing SCA snapshots were preserved.')
            ScaPolicy.objects.filter(tenant=tenant, endpoint=endpoint, source_namespace=connection.source_namespace).delete()
            ScaPolicy.objects.bulk_create(policies, batch_size=100)
            ScaCheck.objects.bulk_create(checks, batch_size=200)
            counts = {'policies': len(policies), 'checks': len(checks), 'failed': sum(check.result == 'failed' for check in checks)}
            ScaSyncState.objects.filter(pk=endpoint.pk, run_token=token).update(source_namespace=connection.source_namespace,
                synced_at=finished, status='success', lease_until=None, run_token=None, counts=counts,
                next_attempt_at=finished+timedelta(hours=1), message='Complete, scan-consistent SCA snapshot saved.')
            log_business_event(event_group='siem', event_type='siem.wazuh.sca', tenant=tenant, actor=actor,
                obj=endpoint, metadata=counts, note='Read-only current configuration assessment snapshot saved.')
        return {'ok': True, 'agent_id': endpoint.agent_id, 'counts': counts}
    except (Exception, KeyboardInterrupt, SystemExit) as error:
        if isinstance(error, ImportUnavailable):
            message = str(error)
        elif isinstance(error, requests.HTTPError) and error.response is not None and error.response.status_code == 403:
            message = 'Manager denied SCA reads. Verify the dedicated account has sca:read for this endpoint.'
        else:
            message = 'SCA source read was unavailable, incomplete, changed during collection or exceeded its safe limit. Existing snapshots were preserved.'
        ScaSyncState.objects.filter(pk=endpoint.pk, run_token=token).update(status='failed', run_token=None, lease_until=None,
            message=message, next_attempt_at=timezone.now()+timedelta(minutes=15))
        if not isinstance(error, Exception):
            raise
        raise ImportUnavailable(message) from None
