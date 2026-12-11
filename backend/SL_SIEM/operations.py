"""Explainable local analysis and human-operated response. No network or AI calls."""
import ipaddress
import math
import re
from collections import defaultdict
from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from Platform_Core.audit import log_business_event
from .models import ThreatIndicator, ThreatMatch, SecurityEvent, BehaviorFinding


class AnalysisError(Exception):
    pass


def indicator_value(kind, value):
    if kind == 'ip':
        try:
            return str(ipaddress.ip_address(value.strip()))
        except ValueError:
            raise AnalysisError('Enter a single valid IPv4 or IPv6 address.') from None
    if kind == 'sha256' and re.fullmatch(r'[A-Fa-f0-9]{64}', value.strip()):
        return value.strip().lower()
    raise AnalysisError('Choose IP address or SHA256 and provide a matching value.')


@transaction.atomic
def correlate_indicators(tenant, *, synthetic, hours=24, actor=None):
    if type(hours) is not int or not 1 <= hours <= 168:
        raise AnalysisError('Choose a correlation window from one hour to seven days.')
    type(tenant).objects.select_for_update().get(pk=tenant.pk)
    now = timezone.now()
    indicators = list(ThreatIndicator.objects.filter(tenant=tenant, is_synthetic=synthetic, enabled=True).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now))[:1001])
    if len(indicators) > 1000:
        raise AnalysisError('The active indicator limit is 1,000. Disable or expire older entries before correlating.')
    by_value = {(row.kind, row.value): row for row in indicators}
    ips = [row.value for row in indicators if row.kind == 'ip']
    hashes = [row.value for row in indicators if row.kind == 'sha256']
    predicate = Q(source_ip__in=ips)
    if hashes:
        forms = hashes+[value.upper() for value in hashes]
        predicate |= Q(analysis__details__fim__sha256_after__in=forms) | Q(analysis__details__fim__sha256_before__in=forms)
    events = SecurityEvent.objects.filter(tenant=tenant, is_synthetic=synthetic,
        endpoint__tenant=tenant, endpoint__is_synthetic=synthetic, timestamp__gte=now-timedelta(hours=hours), timestamp__lte=now).filter(predicate)
    rows = list(events.select_related('analysis').defer('raw').order_by('id')[:5001])
    if len(rows) > 5000:
        raise AnalysisError('More than 5,000 candidate observations match this window. Narrow the period; no partial correlation was saved.')
    created = 0
    for event in rows:
        observed = []
        if event.source_ip:
            observed.append(('ip', str(ipaddress.ip_address(event.source_ip)), 'source_ip'))
        analysis = getattr(event, 'analysis', None)
        fim = analysis.details.get('fim', {}) if analysis and isinstance(analysis.details, dict) else {}
        if isinstance(fim, dict):
            observed += [('sha256', str(fim.get(key, '')).lower(), key) for key in ('sha256_after', 'sha256_before')]
        for kind, value, field in observed:
            indicator = by_value.get((kind, value))
            if indicator is None:
                continue
            _, fresh = ThreatMatch.objects.get_or_create(indicator=indicator, event=event, defaults={
                'tenant': tenant, 'is_synthetic': synthetic, 'matched_field': field,
                'indicator_snapshot': {'kind': kind, 'value': value, 'title': indicator.title,
                    'provenance': indicator.provenance, 'confidence': indicator.confidence,
                    'expires_at': indicator.expires_at.isoformat() if indicator.expires_at else None}})
            created += int(fresh)
    result = {'active_indicators': len(indicators), 'matching_observations': len(rows), 'new_matches': created,
        'hours': hours, 'generated_at': now.isoformat(),
        'explanation': 'Exact retrospective matches against reported source IPs and retained before/after file SHA256 evidence. Matches require analyst validation; no external reputation request or endpoint action was performed.'}
    log_business_event(event_group='siem', event_type='siem.intelligence.correlated', tenant=tenant, actor=actor, metadata=result)
    return result


@transaction.atomic
def analyze_behavior(tenant, *, synthetic, actor=None, now=None):
    """Compare the latest completed hour to the preceding seven stored days.

    Requires at least 3 observed days spanning 72 hours per identity. The baseline
    is an observation comparison, never a claim of complete activity or intent.
    """
    type(tenant).objects.select_for_update().get(pk=tenant.pk)
    now = now or timezone.now()
    end = now.replace(minute=0, second=0, microsecond=0)
    start, baseline_start = end-timedelta(hours=1), end-timedelta(hours=169)
    records = list(SecurityEvent.objects.filter(tenant=tenant, is_synthetic=synthetic,
        endpoint__tenant=tenant, endpoint__is_synthetic=synthetic, timestamp__gte=baseline_start, timestamp__lt=end,
        category__in=['authentication_failure', 'authentication_success']).exclude(username='').order_by('timestamp', 'id').values(
            'id', 'endpoint_id', 'username', 'source_ip', 'timestamp', 'category')[:50001])
    if len(records) > 50000:
        raise AnalysisError('The seven-day authentication comparison exceeds 50,000 observations. No partial analysis was saved.')
    baseline, recent = defaultdict(list), defaultdict(list)
    for row in records:
        (baseline if row['timestamp'] < start else recent)[(row['endpoint_id'], row['username'])].append(row)
    candidates, skipped = [], 0
    for identity, rows in recent.items():
        history = baseline[identity]
        days = {row['timestamp'].date() for row in history}
        if len(history) < 20 or len(days) < 3 or min((row['timestamp'] for row in history), default=start) > start-timedelta(hours=72):
            skipped += 1
            continue
        failures = [row for row in rows if row['category'] == 'authentication_failure']
        prior_failures = sum(row['category'] == 'authentication_failure' for row in history)
        threshold = max(10, math.ceil(prior_failures/168*5))
        if len(failures) >= threshold:
            candidates.append((identity, 'failed_signin_increase', 'Failed sign-ins increased against the stored baseline',
                f'{len(failures)} failures in the latest completed hour; threshold {threshold} (at least 10 and five times the preceding seven-day hourly average).',
                {'current_failures': len(failures), 'baseline_failures': prior_failures, 'baseline_hours': 168,
                    'threshold': threshold, 'observed_baseline_days': len(days), 'event_ids': [str(row['id']) for row in failures[-20:]]}))
        known_ips = {row['source_ip'] for row in history if row['source_ip']}
        novel = [row for row in rows if row['category'] == 'authentication_success' and row['source_ip'] and row['source_ip'] not in known_ips]
        if known_ips and novel:
            candidates.append((identity, 'new_signin_source', 'Successful sign-in from a source absent in the stored baseline',
                f'{len(novel)} successful sign-in observations used source IPs absent from this endpoint/user baseline. Shared proxies, mobility and incomplete collection may explain this.',
                {'new_sources': sorted({row['source_ip'] for row in novel})[:20], 'baseline_sources': len(known_ips),
                    'observed_baseline_days': len(days), 'event_ids': [str(row['id']) for row in novel[-20:]]}))
    if len(candidates) > 1000:
        raise AnalysisError('More than 1,000 comparisons need review. No partial finding set was saved.')
    created = 0
    for (endpoint, principal), kind, title, explanation, evidence in candidates:
        evidence.update(baseline_start=baseline_start.isoformat(), baseline_end=start.isoformat(),
            method='Deterministic observation comparison v1; no AI', limitations='Stored observations can be incomplete. A deviation is a review cue, not proof of compromise.')
        _, fresh = BehaviorFinding.objects.get_or_create(tenant=tenant, is_synthetic=synthetic, endpoint_id=endpoint,
            principal=principal, kind=kind, window_start=start, defaults={'window_end': end, 'title': title,
                'explanation': explanation, 'evidence': evidence})
        created += int(fresh)
    result = {'observations': len(records), 'identities_compared': len(recent)-skipped, 'insufficient_baseline': skipped,
        'new_findings': created, 'window_start': start.isoformat(), 'window_end': end.isoformat(),
        'explanation': 'Local rules compare the latest completed hour with seven stored days. At least 20 observations on three days spanning 72 hours are required for each identity. Missing history produces no risk conclusion; no AI or external request is used.'}
    log_business_event(event_group='siem', event_type='siem.behavior.analyzed', tenant=tenant, actor=actor, metadata=result)
    return result


PLAYBOOKS = {
    'authentication': {'title': 'Suspicious authentication investigation', 'version': 1, 'steps': [
        ('Validate identity and scope', 'Review the source observations, confirm the affected user and endpoint, and check whether the activity was expected.'),
        ('Agree an authorized response', 'Record the ICT owner, approved change or containment decision, evidence preservation and business impact. Perform any approved changes through your established administrative tools.'),
        ('Verify and close the loop', 'Review subsequent source observations, verify the approved change with its owner and record residual risk and follow-up actions.')]},
    'malware': {'title': 'Endpoint threat investigation', 'version': 1, 'steps': [
        ('Validate detection evidence', 'Review source rule, file/hash and affected endpoint. Preserve relevant source evidence and assess whether the detection is confirmed.'),
        ('Coordinate approved containment', 'Document the incident lead and endpoint owner, the approved containment plan and any required service continuity arrangements. Execute approved actions only using established administrative tools.'),
        ('Verify recovery and lessons', 'Confirm the approved remediation and recovery with the endpoint owner. Review fresh source evidence and document residual exposure and lessons.')]},
    'remediation': {'title': 'Exposure remediation coordination', 'version': 1, 'steps': [
        ('Confirm exposure and ownership', 'Validate the affected package/version or configuration check against current source evidence. Name the ICT owner and assess service impact.'),
        ('Plan the approved change', 'Document the change approval, maintenance window, testing and rollback plan. Changes are performed outside this checklist through approved tools.'),
        ('Verify source and business outcome', 'Collect fresh Wazuh state, verify the affected service, and update the remediation or control register with evidence.')]},
}
