"""Bounded manual import of Wazuh alert events into tenant-scoped ERP records."""
import hashlib
import fnmatch
import ipaddress
import json
import time
import uuid
from datetime import timedelta

import requests
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from .models import (
    DetectionRule,
    Endpoint,
    SecurityAlert,
    SecurityEvent,
    WazuhConnection,
    WazuhImportCheckpoint,
    WazuhImportState,
)
from .providers import SnapshotTooLarge, WazuhProvider
from .analysis import extract_analysis, project_events


class ImportUnavailable(Exception):
    retry_after = 0


class ImportLimitExceeded(ImportUnavailable):
    pass


class ImportCancelled(ImportUnavailable):
    pass


def text(value, maximum):
    return value[:maximum] if isinstance(value, str) else ''


def ip(value):
    try:
        return str(ipaddress.ip_address(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def severity(level):
    if type(level) is not int or not 0 <= level <= 15:
        raise ValueError('Invalid Wazuh rule level.')
    return 'critical' if level >= 13 else 'high' if level >= 10 else 'medium' if level >= 7 else 'low' if level >= 4 else 'informational'


def normalize(document, connection_id, source_namespace=None):
    source = document.get('_source')
    if not isinstance(source, dict) or not all(isinstance(document.get(key), str) and document[key] for key in ('_id', '_index')):
        raise ValueError('Invalid alert identity.')
    agent, rule = source.get('agent'), source.get('rule')
    if not isinstance(agent, dict) or not isinstance(rule, dict):
        raise ValueError('Missing endpoint or rule.')
    agent_id, rule_id = agent.get('id'), str(rule.get('id', '')) if isinstance(rule.get('id'), (str, int)) else ''
    if not isinstance(agent_id, str) or not agent_id or len(agent_id) > 80 or not rule_id or len(rule_id) > 80:
        raise ValueError('Invalid endpoint or rule identity.')
    observed = parse_datetime(source.get('timestamp', ''))
    if observed is None or timezone.is_naive(observed):
        raise ValueError('Invalid alert timestamp.')
    groups = rule.get('groups') if isinstance(rule.get('groups'), list) else []
    group_text = ' '.join(item for item in groups if isinstance(item, str)).lower()
    category = next((name for marker, name in [('authentication_failed', 'authentication_failure'),
        ('authentication_success', 'authentication_success'), ('syscheck', 'file_integrity'),
        ('malware', 'malware'), ('powershell', 'powershell'), ('sca', 'configuration_assessment')] if marker in group_text), 'security_alert')
    data = source.get('data') if isinstance(source.get('data'), dict) else {}
    mitre = rule.get('mitre') if isinstance(rule.get('mitre'), dict) else {}
    technique_ids = mitre.get('id') if isinstance(mitre.get('id'), list) else []
    technique = text(technique_ids[0], 20) if technique_ids else ''
    identity = hashlib.sha256(json.dumps([str(source_namespace or connection_id), document['_index'], document['_id']]).encode()).hexdigest()
    # Keep a bounded working copy. The Indexer remains the full evidence source.
    retained = {key: source[key] for key in ('timestamp', 'agent', 'rule', 'decoder', 'location', 'data', 'full_log', 'syscheck') if key in source}
    truncated = len(json.dumps(retained).encode()) > 48000
    if truncated:
        retained = {'timestamp': source.get('timestamp'), 'agent': {'id': agent_id, 'name': text(agent.get('name'), 180)},
            'rule': {'id': rule_id, 'description': text(rule.get('description'), 500), 'level': rule.get('level')},
            'full_log': text(source.get('full_log'), 16000)}
    raw = {'index': text(document['_index'], 255), 'document_id': text(document['_id'], 1024),
        'connection_id': str(connection_id), 'source_truncated': truncated, 'source': retained}
    if truncated:
        while len(json.dumps(raw).encode()) > 65536:
            retained['full_log'] = retained['full_log'][:len(retained['full_log']) // 2]
    description = text(rule.get('description'), 500) or 'Security rule ' + rule_id
    return {'source_id': identity, 'timestamp': observed, 'agent_id': agent_id,
        'hostname': text(agent.get('name'), 180) or 'Endpoint agent ' + agent_id, 'ip_address': ip(agent.get('ip')),
        'rule_code': 'WAZUH-' + hashlib.sha256(rule_id.encode()).hexdigest()[:20],
        'rule_name': text(rule.get('description'), 180) or 'Security rule ' + rule_id,
        'category': category, 'description': description, 'severity': severity(rule.get('level')),
        'username': text(data.get('srcuser') or data.get('dstuser') or data.get('user'), 120),
        'source_ip': ip(data.get('srcip')), 'technique': technique, 'raw': raw,
        'analysis': extract_analysis({**source, '_retained_source_truncated': truncated}, category=category, technique=technique)}


def import_status(tenant, connection=None):
    if connection is None:
        connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    state = WazuhImportState.objects.filter(connection=connection).first() if connection else None
    if not state:
        return {'status': 'never', 'message': 'No Wazuh alert import has run.', 'counts': {}}
    expired = state.status == 'running' and state.lease_until and state.lease_until <= timezone.now()
    checkpoint = WazuhImportCheckpoint.objects.filter(
        tenant=tenant, source_namespace=connection.source_namespace
    ).first() if connection else None
    return {'status': 'interrupted' if expired else state.status, 'message': 'The previous import was interrupted. It can be retried.' if expired else state.message,
        'started_at': state.started_at, 'finished_at': state.finished_at, 'window_start': state.window_start,
        'window_end': state.window_end, 'counts': state.counts, 'attempts': state.attempts,
        'cancel_requested_at': state.cancel_requested_at,
        'last_successful_end': checkpoint.last_successful_end if checkpoint else None}


def cancel_wazuh_import(tenant):
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    if not connection:
        return {'ok': False, **import_status(tenant)}
    now = timezone.now()
    requested = WazuhImportState.objects.filter(
        connection=connection, status='running', lease_until__gt=now
    ).update(cancel_requested_at=now)
    if not requested:
        return {'ok': False, **import_status(tenant, connection=connection)}
    return {'ok': True, **import_status(tenant, connection=connection)}


def _retryable(error):
    if isinstance(error, requests.exceptions.SSLError):
        return False
    if isinstance(error, (requests.Timeout, requests.ConnectionError)):
        return True
    return (
        isinstance(error, requests.HTTPError)
        and error.response is not None
        and error.response.status_code in (429, 500, 502, 503, 504)
    )


def sync_wazuh(
    tenant,
    *,
    minutes=15,
    maximum=1000,
    actor=None,
    start=None,
    end=None,
    incremental=False,
    overlap_minutes=5,
    retry_attempts=1,
    checkpointed=False,
    expected_checkpoint=None,
):
    if type(minutes) is not int or not 1 <= minutes <= 1440 or type(maximum) is not int or not 1 <= maximum <= 5000:
        raise ImportUnavailable('Choose a window of 1–1440 minutes and a limit of 1–5000 alerts.')
    if type(overlap_minutes) is not int or not 0 <= overlap_minutes <= 60:
        raise ImportUnavailable('Choose an overlap between 0 and 60 minutes.')
    if type(retry_attempts) is not int or not 1 <= retry_attempts <= 5:
        raise ImportUnavailable('Choose between 1 and 5 bounded import attempts.')
    if incremental and (start is not None or end is not None):
        raise ImportUnavailable('Incremental imports choose their own checkpoint window.')
    if checkpointed and (incremental or start is None or end is None):
        raise ImportUnavailable('Checkpointed worker imports require an explicit bounded window.')
    if not tenant.is_active or tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(tenant):
        raise ImportUnavailable('SIEM must be enabled for this active organization.')
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    if not connection:
        raise ImportUnavailable('Save and enable this organization\'s Wazuh connection first.')
    token, now = uuid.uuid4(), timezone.now()
    end = end or now
    if incremental:
        checkpoint = WazuhImportCheckpoint.objects.filter(
            tenant=tenant, source_namespace=connection.source_namespace
        ).first()
        if checkpoint and checkpoint.last_successful_end:
            earliest = now - timedelta(minutes=minutes)
            if checkpoint.last_successful_end < earliest:
                raise ImportUnavailable('The incremental checkpoint is older than its safe window. Run a bounded backfill before resuming incremental sync.')
            start = max(
                checkpoint.last_successful_end - timedelta(minutes=overlap_minutes),
                earliest,
            )
        else:
            start = now - timedelta(minutes=minutes)
    else:
        start = start or now - timedelta(minutes=minutes)
    if (
        timezone.is_naive(start)
        or timezone.is_naive(end)
        or start >= end
        or end - start > timedelta(minutes=1440)
        or end > now + timedelta(minutes=1)
    ):
        raise ImportUnavailable('Choose a timezone-aware import range of at most 24 hours that ends no later than one minute in the future.')
    # Construct the provider before claiming a job: disabled/untrusted connections
    # cannot produce a misleading running state.
    try:
        provider = WazuhProvider(tenant, connection=connection)
    except (ImproperlyConfigured, OSError, ValueError) as error:
        raise ImportUnavailable('The Wazuh connection is unavailable. Verify its saved credentials, organization scope and trusted certificates.') from None
    state = None
    checkpoint = None
    try:
        with transaction.atomic():
            state, _ = WazuhImportState.objects.get_or_create(connection=connection)
            checkpoint, _ = WazuhImportCheckpoint.objects.get_or_create(
                tenant=tenant, source_namespace=connection.source_namespace
            )
            claimed_checkpoint = WazuhImportCheckpoint.objects.filter(pk=checkpoint.pk).filter(
                Q(lease_until__isnull=True) | Q(lease_until__lte=now)
            ).update(run_token=token, lease_until=now + timedelta(minutes=15))
            if not claimed_checkpoint:
                raise ImportUnavailable('An import is already running for this Wazuh source.')
            if checkpointed:
                checkpoint.refresh_from_db()
                if checkpoint.last_successful_end != expected_checkpoint:
                    raise ImportUnavailable('The source checkpoint changed. Replan the next window.')
            claimed_state = WazuhImportState.objects.filter(pk=state.pk).filter(
                Q(lease_until__isnull=True) | Q(lease_until__lte=now)
            ).update(
                run_token=token,
                lease_until=now + timedelta(minutes=15),
                status='running',
                cancel_requested_at=None,
                attempts=0,
                started_at=now,
                finished_at=None,
                window_start=start,
                window_end=end,
                counts={},
                message='Reading an alert snapshot from Wazuh.',
            )
            if not claimed_state:
                raise ImportUnavailable('An import is already running for this organization.')
        stage = 'Wazuh alert snapshot'
        try:
            documents = None
            for attempt in range(1, retry_attempts + 1):
                WazuhImportState.objects.filter(pk=state.pk, run_token=token).update(attempts=attempt)
                try:
                    documents = provider.alert_snapshot(start=start, end=end, maximum=maximum)
                    break
                except requests.RequestException as error:
                    if attempt >= retry_attempts or not _retryable(error):
                        raise
                    time.sleep(min(2 ** (attempt - 1), 4))
            stage = 'Wazuh alert field validation'
            if not isinstance(documents, list) or len(documents) > maximum:
                raise ValueError('Invalid snapshot size.')
            normalized = [normalize(document, connection.pk, connection.source_namespace) for document in documents]
            # Wazuh's date index compares millisecond buckets while source
            # timestamps and our checkpoint can retain microseconds. Validate
            # exactly those inclusive query buckets; preserve original event
            # times and the requested checkpoint. Replay deduplicates boundaries.
            indexed_start = start - timedelta(microseconds=start.microsecond % 1000)
            indexed_end = end - timedelta(microseconds=end.microsecond % 1000) + timedelta(milliseconds=1)
            if any(not indexed_start <= item['timestamp'] < indexed_end for item in normalized) or any(
                    not fnmatch.fnmatchcase(document['_index'], connection.index_pattern) for document in documents):
                raise ValueError('An alert is outside the approved source or time window.')
            stage = 'ERP record storage'
            counts = {'received': len(documents), 'events_created': 0, 'duplicates': 0, 'alerts_created': 0, 'endpoints_seen': 0}
            endpoints_seen = set()
            with transaction.atomic():
                current = WazuhConnection.objects.select_for_update().get(pk=connection.pk, tenant=tenant)
                current_state = WazuhImportState.objects.select_for_update().get(pk=state.pk)
                current_checkpoint = WazuhImportCheckpoint.objects.select_for_update().get(pk=checkpoint.pk)
                if current_state.cancel_requested_at:
                    raise ImportCancelled('The Wazuh import was cancelled before records were committed.')
                if (
                    current.updated_at != connection.updated_at
                    or not current.is_active
                    or current_state.run_token != token
                    or current_checkpoint.run_token != token
                ):
                    raise ImportUnavailable('Connection settings or import ownership changed. No records from this run were saved.')
                # Bound database work by batch size, rather than issuing multiple
                # INSERT/select/savepoint sequences for every log in a replay.
                endpoints = {row.agent_id: row for row in Endpoint.objects.filter(
                    tenant=tenant, provider='wazuh', agent_id__in={item['agent_id'] for item in normalized})}
                known = set(SecurityEvent.objects.filter(tenant=tenant, provider='wazuh',
                    source_id__in=[item['source_id'] for item in normalized]).values_list('source_id', flat=True))
                changed, fresh_items, events, rules = {}, [], [], {}
                for item in normalized:
                    endpoint = endpoints.get(item['agent_id'])
                    if endpoint is None:
                        endpoint, _ = Endpoint.objects.get_or_create(tenant=tenant, provider='wazuh', agent_id=item['agent_id'], defaults={
                            'hostname': item['hostname'], 'ip_address': item['ip_address'], 'operating_system': 'Not collected',
                            'status': 'unknown', 'last_seen': item['timestamp'], 'is_synthetic': False})
                        endpoints[item['agent_id']] = endpoint
                    if item['timestamp'] >= endpoint.last_seen:
                        endpoint.hostname, endpoint.ip_address, endpoint.last_seen = item['hostname'], item['ip_address'], item['timestamp']
                        changed[endpoint.pk] = endpoint
                    endpoints_seen.add(endpoint.pk)
                    if item['source_id'] in known:
                        counts['duplicates'] += 1
                        continue  # Never reset analyst decisions when replaying.
                    known.add(item['source_id'])
                    fresh_items.append(item)
                    events.append(SecurityEvent(tenant=tenant, provider='wazuh', source_id=item['source_id'],
                        endpoint=endpoint, is_synthetic=False, **{key: item[key] for key in (
                            'timestamp', 'category', 'description', 'severity', 'username', 'source_ip', 'technique', 'raw')},
                        action=item['category']))
                    if item['rule_code'] not in rules:
                        rule, _ = DetectionRule.objects.get_or_create(tenant=tenant, code=item['rule_code'], defaults={
                            'name': item['rule_name'], 'category': item['category'], 'severity': item['severity'],
                            'technique': item['technique'], 'is_synthetic': False})
                        if rule.is_synthetic:
                            raise ImportUnavailable('An imported rule conflicts with a simulation rule. No records were saved.')
                        rules[item['rule_code']] = rule
                if changed:
                    Endpoint.objects.bulk_update(list(changed.values()), ['hostname', 'ip_address', 'last_seen'], batch_size=200)
                SecurityEvent.objects.bulk_create(events, batch_size=200)
                project_events(events, [item['analysis'] for item in fresh_items])
                candidates = []
                for item, event in zip(fresh_items, events):
                    rule = rules[item['rule_code']]
                    if rule.enabled:
                        key = hashlib.sha256(('wazuh:' + item['source_id']).encode()).hexdigest()
                        candidates.append((key, item, event, rule))
                existing_alerts = {row.dedup_key: row for row in SecurityAlert.objects.filter(
                    tenant=tenant, dedup_key__in=[key for key, *_ in candidates])}
                alerts, evidence = [], []
                for key, item, event, rule in candidates:
                    alert = existing_alerts.get(key)
                    if alert is None:
                        alert = SecurityAlert(tenant=tenant, dedup_key=key, endpoint=event.endpoint, rule=rule,
                            title=item['description'][:250], severity=item['severity'], is_synthetic=False,
                            explanation='Imported Wazuh detection. Review the source event and full Indexer evidence before confirming an incident.')
                        alerts.append(alert)
                    evidence.append(SecurityAlert.evidence.through(securityalert_id=alert.pk, securityevent_id=event.pk))
                SecurityAlert.objects.bulk_create(alerts, batch_size=200)
                SecurityAlert.evidence.through.objects.bulk_create(evidence, ignore_conflicts=True, batch_size=200)
                counts['events_created'], counts['alerts_created'] = len(events), len(alerts)
                counts['endpoints_seen'] = len(endpoints_seen)
                finished = timezone.now()
                WazuhImportState.objects.filter(pk=state.pk, run_token=token).update(status='success', lease_until=None,
                    finished_at=finished, counts=counts, message='Wazuh alert events imported. Review detections before classifying incidents.')
                checkpoint_updates = {'run_token': None, 'lease_until': None}
                if (incremental or checkpointed) and (
                    current_checkpoint.last_successful_end is None
                    or end > current_checkpoint.last_successful_end
                ):
                    checkpoint_updates['last_successful_end'] = end
                WazuhImportCheckpoint.objects.filter(pk=checkpoint.pk, run_token=token).update(**checkpoint_updates)
                log_business_event(event_group='siem', event_type='siem.wazuh.imported', tenant=tenant, actor=actor,
                    obj=connection, metadata=counts, note='Bounded Wazuh alert snapshot imported; no endpoint response action was performed.')
            return {'ok': True, **import_status(tenant, connection=connection)}
        except (Exception, KeyboardInterrupt, SystemExit) as error:
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                status, message = 'interrupted', 'The Wazuh import was interrupted; retry from the saved checkpoint.'
            elif isinstance(error, SnapshotTooLarge):
                status, message = 'failed', 'The alert batch exceeded its safe limit. Retry a smaller window; no checkpoint was advanced.'
            elif isinstance(error, ImportCancelled):
                status, message = 'cancelled', str(error)
            elif isinstance(error, ImportUnavailable):
                status, message = 'failed', str(error)
            elif isinstance(error, requests.exceptions.HTTPError):
                code = error.response.status_code if error.response is not None else 'error'
                hint = {
                    400: 'The Indexer rejected the query format or values. Check connector compatibility with its installed version.',
                    401: 'API authentication failed. Check the saved service-account credentials.',
                    403: 'Access was denied. Check read permissions for the approved alert index.',
                    404: 'The approved alert index or API route was not found.',
                    429: 'The Indexer is busy. Retry a smaller time window later.',
                }.get(code, 'Check Indexer availability and retry.')
                status, message = 'failed', f'{stage}: HTTP {code}. {hint}'
            elif isinstance(error, requests.exceptions.SSLError):
                status, message = 'failed', f'{stage}: HTTPS certificate verification failed.'
            elif isinstance(error, requests.RequestException):
                status, message = 'failed', f'{stage}: network request failed. Keep the tunnel open and retry.'
            elif isinstance(error, ValueError) and stage == 'Wazuh alert snapshot':
                status, message = 'failed', 'The alert snapshot was incomplete or exceeded its limit. Reduce the time window or increase the alert limit. No records were saved.'
            else:
                status, message = 'failed', f'{stage}: import could not complete ({type(error).__name__}). No records from this run were saved.'
            if state is not None:
                WazuhImportState.objects.filter(pk=state.pk, run_token=token).update(
                    status=status,
                    lease_until=None,
                    cancel_requested_at=None,
                    finished_at=timezone.now(),
                    counts={},
                    message=message,
                )
            if checkpoint is not None:
                WazuhImportCheckpoint.objects.filter(pk=checkpoint.pk, run_token=token).update(
                    run_token=None, lease_until=None
                )
            log_business_event(event_group='siem', event_type='siem.wazuh.imported', tenant=tenant, actor=actor,
                    status='cancelled' if status == 'cancelled' else 'failed',
                    obj=connection, note=message)
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            failure = ImportLimitExceeded(message) if isinstance(error, SnapshotTooLarge) else ImportUnavailable(message)
            if isinstance(error, requests.HTTPError) and error.response is not None:
                try:
                    failure.retry_after = min(3600, max(0, int(error.response.headers.get('Retry-After', 0))))
                except (TypeError, ValueError):
                    pass
            raise failure from None
    finally:
        provider.close()
