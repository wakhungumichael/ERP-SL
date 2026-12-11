"""Read-only, bounded vulnerability state snapshots, one endpoint at a time."""
import fnmatch
import hashlib
import json
import math
import re
import uuid
from datetime import timedelta
from urllib.parse import urlsplit
import requests
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from .analysis import mapping, scalar
from .ingestion import ImportUnavailable
from .models import Endpoint, VulnerabilityFinding, VulnerabilityNote, WazuhConnection, WazuhVulnerabilityState
from .providers import SnapshotTooLarge, WazuhProvider


def vulnerability_status(tenant):
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first()
    states = WazuhVulnerabilityState.objects.filter(endpoint__tenant=tenant)
    latest = states.order_by(F('synced_at').desc(nulls_last=True)).first()
    return {'enabled': bool(connection and connection.vulnerabilities_enabled),
        'configured': bool(connection and connection.enabled),
        'index_pattern': connection.vulnerability_index_pattern if connection else 'wazuh-states-vulnerabilities-*',
        'endpoints_collected': states.filter(synced_at__isnull=False).count(),
        'endpoints_total': Endpoint.objects.filter(tenant=tenant, provider='wazuh', inventory_present=True).exclude(agent_id='000').count(),
        'open_findings': VulnerabilityFinding.objects.filter(tenant=tenant, provider='wazuh', is_synthetic=False, status='open').count(),
        'last_synced_at': latest.synced_at if latest else None,
        'latest_attempt': dict(states.order_by('-last_attempt_at').values('status', 'message').first() or {}),
        'collection': 'Bounded endpoint snapshots; one endpoint per background alert cycle. Refresh coverage is shown separately from alert freshness.'}


def normalize_finding(document, connection, endpoint):
    if not isinstance(document, dict) or not isinstance(document.get('_index'), str) or not isinstance(document.get('_id'), str):
        raise ValueError('Invalid vulnerability identity.')
    if not fnmatch.fnmatchcase(document['_index'], connection.vulnerability_index_pattern) or not document['_id']:
        raise ValueError('Vulnerability is outside the approved source.')
    source = mapping(document.get('_source'))
    if mapping(source.get('agent')).get('id') != endpoint.agent_id:
        raise ValueError('Vulnerability belongs to a different endpoint.')
    vulnerability, package = mapping(source.get('vulnerability')), mapping(source.get('package'))
    reference = scalar(vulnerability.get('id'), 80)
    name = scalar(package.get('name'), 180)
    if not reference or not name:
        raise ValueError('Missing vulnerability or package identity.')
    severity = scalar(vulnerability.get('severity'), 30).lower()
    severity = severity if severity in ('critical', 'high', 'medium', 'low', 'informational') else 'unknown'
    score = mapping(vulnerability.get('score')).get('base')
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 10):
        raise ValueError('Invalid CVSS score.')
    def date(key):
        value = vulnerability.get(key)
        if value in (None, ''):
            return None
        parsed = parse_datetime(value) if isinstance(value, str) else None
        if parsed is None or timezone.is_naive(parsed):
            raise ValueError('Invalid vulnerability timestamp.')
        return parsed
    scanner = mapping(vulnerability.get('scanner'))
    url = scalar(scanner.get('reference'), 500)
    if urlsplit(url).scheme != 'https' or not urlsplit(url).hostname or urlsplit(url).username or urlsplit(url).password:
        url = ''
    return {'source_id': hashlib.sha256(json.dumps([str(connection.source_namespace), document['_index'], document['_id']]).encode()).hexdigest(),
        'reference': reference, 'software': name, 'severity': severity,
        'package_version': scalar(package.get('version')), 'package_architecture': scalar(package.get('architecture'), 80),
        'description': scalar(vulnerability.get('description'), 8000), 'cvss_score': score,
        'detected_at': date('detected_at'), 'published_at': date('published_at'),
        'under_evaluation': vulnerability.get('under_evaluation') is True, 'reference_url': url,
        'recommendation': scalar(scanner.get('condition'), 500) or 'Review the affected version and vendor guidance; test an approved update and verify the next Wazuh inventory.'}


def next_endpoint(tenant):
    return Endpoint.objects.filter(tenant=tenant, provider='wazuh', is_synthetic=False, inventory_present=True).exclude(agent_id='000').filter(
        Q(vulnerability_sync__isnull=True) | Q(vulnerability_sync__next_attempt_at__lte=timezone.now())
    ).exclude(vulnerability_sync__lease_until__gt=timezone.now()).order_by(
        F('vulnerability_sync__last_attempt_at').asc(nulls_first=True), 'agent_id').first()


def sync_vulnerabilities(tenant, *, endpoint=None, actor=None):
    if not tenant.is_active or tenant.status != 'active' or 'siem' not in get_active_tenant_module_slugs(tenant):
        raise ImportUnavailable('SIEM must be enabled for this active organization.')
    connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True, enabled=True, vulnerabilities_enabled=True).first()
    if not connection:
        raise ImportUnavailable('Enable vulnerability collection in this organization’s active Wazuh profile first.')
    endpoint = endpoint or next_endpoint(tenant)
    if endpoint is None:
        return {'ok': True, 'message': 'No endpoint is due for a vulnerability refresh.', 'counts': {}}
    if endpoint.tenant_id != tenant.pk or endpoint.provider != 'wazuh' or endpoint.is_synthetic or endpoint.agent_id == '000':
        raise ImportUnavailable('Choose a Wazuh endpoint in this organization.')
    token, now = uuid.uuid4(), timezone.now()
    state, _ = WazuhVulnerabilityState.objects.get_or_create(endpoint=endpoint)
    if not WazuhVulnerabilityState.objects.filter(pk=state.pk).filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now)).update(
            run_token=token, lease_until=now+timedelta(minutes=5), status='running', last_attempt_at=now):
        raise ImportUnavailable('A vulnerability snapshot is already running for this endpoint.')
    try:
        with WazuhProvider(tenant, connection=connection) as provider:
            documents = provider.vulnerability_snapshot(index_pattern=connection.vulnerability_index_pattern, agent_id=endpoint.agent_id)
        normalized = [normalize_finding(document, connection, endpoint) for document in documents]
        identities = [item['source_id'] for item in normalized]
        if len(set(identities)) != len(identities):
            raise ValueError('Repeated vulnerability identity.')
        with transaction.atomic():
            current = WazuhConnection.objects.select_for_update().get(pk=connection.pk)
            state = WazuhVulnerabilityState.objects.select_for_update().get(pk=endpoint.pk)
            if current.updated_at != connection.updated_at or not current.is_active or not current.enabled or not current.vulnerabilities_enabled or state.run_token != token:
                raise ImportUnavailable('The active connection changed; no vulnerability records were saved.')
            existing = {finding.source_id: finding for finding in VulnerabilityFinding.objects.filter(
                tenant=tenant, endpoint=endpoint, provider='wazuh', source_namespace=connection.source_namespace)}
            created, changed, reopened_notes = [], [], []
            finished = timezone.now()
            for item in normalized:
                finding = existing.get(item['source_id'])
                if finding is None:
                    finding = VulnerabilityFinding(tenant=tenant, endpoint=endpoint, provider='wazuh', is_synthetic=False,
                        source_namespace=connection.source_namespace, **item)
                    created.append(finding)
                else:
                    if finding.status == 'resolved' and finding.remediation_status == 'closed':
                        finding.remediation_status = 'new'
                        reopened_notes.append(VulnerabilityNote(tenant=tenant, finding=finding, is_synthetic=False,
                            text='Wazuh reports this finding again; remediation reopened for review.',
                            from_status='closed', to_status='new'))
                    for key, value in item.items():
                        setattr(finding, key, value)
                    changed.append(finding)
                finding.status, finding.source_synced_at, finding.resolution_reason = 'open', finished, ''
            VulnerabilityFinding.objects.bulk_create(created, batch_size=200)
            if changed:
                VulnerabilityFinding.objects.bulk_update(changed, [key for key in normalized[0] if key != 'source_id']+
                    ['status', 'source_synced_at', 'resolution_reason', 'remediation_status'], batch_size=200)
            VulnerabilityNote.objects.bulk_create(reopened_notes, batch_size=200)
            disappeared = VulnerabilityFinding.objects.filter(tenant=tenant, endpoint=endpoint, provider='wazuh',
                source_namespace=connection.source_namespace, status='open').exclude(source_id__in=identities).update(
                    status='resolved', source_synced_at=finished, resolution_reason='No longer reported in a complete endpoint state snapshot.')
            counts = {'received': len(documents), 'created': len(created), 'updated': len(changed), 'no_longer_reported': disappeared}
            WazuhVulnerabilityState.objects.filter(pk=endpoint.pk, run_token=token).update(
                source_namespace=connection.source_namespace, index_pattern=connection.vulnerability_index_pattern,
                lease_until=None, status='success', synced_at=finished, next_attempt_at=finished+timedelta(hours=1),
                counts=counts, message='Complete endpoint vulnerability snapshot saved.')
            log_business_event(event_group='siem', event_type='siem.wazuh.vulnerabilities', tenant=tenant,
                actor=actor, obj=endpoint, metadata=counts, note='Read-only endpoint vulnerability snapshot saved.')
        return {'ok': True, 'agent_id': endpoint.agent_id, 'counts': counts}
    except (Exception, KeyboardInterrupt, SystemExit) as error:
        if isinstance(error, ImportUnavailable):
            message = str(error)
        elif isinstance(error, requests.HTTPError):
            code = error.response.status_code if error.response is not None else 'error'
            message = {403: 'Indexer denied vulnerability access. Verify scoped state-index read and snapshot create/search/delete permissions.',
                404: 'The vulnerability state index or snapshot API was not found. Verify the configured index and Indexer PIT support.',
                401: 'Indexer authentication failed. Verify the saved service account.',
                429: 'Indexer is busy. Vulnerability collection will retry later.'}.get(code, 'Vulnerability state query failed. Verify the Indexer service and read permissions.')
        elif isinstance(error, SnapshotTooLarge):
            message = 'The paginated vulnerability snapshot exceeded its safe count, byte or time budget. Existing findings were preserved.'
        elif isinstance(error, (ValueError, ImproperlyConfigured)):
            message = 'The vulnerability snapshot or connection configuration was invalid or incomplete. Existing findings were preserved.'
        else:
            message = 'Vulnerability collection was interrupted or unavailable. Existing findings were preserved.'
        WazuhVulnerabilityState.objects.filter(pk=endpoint.pk, run_token=token).update(status='failed', lease_until=None,
            next_attempt_at=timezone.now()+timedelta(minutes=5), message=message)
        if isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        raise ImportUnavailable(message) from None
