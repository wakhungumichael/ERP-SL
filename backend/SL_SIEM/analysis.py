"""Local evidence projections. Reads retained observations, never calls Wazuh."""
import re
from django.db import transaction
from .models import EventAnalysis, EventTactic, EventTechnique, SecurityEvent


def scalar(value, maximum=255):
    return str(value)[:maximum] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def mapping(value):
    return value if isinstance(value, dict) else {}


def extract_analysis(source, *, category='', technique=''):
    source = mapping(source)
    rule = mapping(source.get('rule'))
    syscheck = mapping(source.get('syscheck'))
    sca = mapping(mapping(source.get('data')).get('sca'))
    check = mapping(sca.get('check'))
    groups = rule.get('groups') if isinstance(rule.get('groups'), list) else []
    policy = sca.get('policy')
    if isinstance(policy, dict):
        policy = policy.get('name') or policy.get('id')
    result = scalar(check.get('result'), 30).lower().strip().replace(' ', '_')
    is_sca = bool(sca) or category == 'configuration_assessment' or 'sca' in groups
    fim = {key: scalar(syscheck.get(key), 1024 if key == 'path' else 128) for key in (
        'path', 'event', 'mode', 'sha256_before', 'sha256_after', 'md5_before', 'md5_after',
        'size_before', 'size_after', 'perm_before', 'perm_after', 'uname_before', 'uname_after')}
    fim['changed_attributes'] = [scalar(value, 80) for value in syscheck.get('changed_attributes', [])[:30]] if isinstance(syscheck.get('changed_attributes'), list) else []
    audit = mapping(syscheck.get('audit'))
    fim['user'] = scalar(mapping(audit.get('user')).get('name'))
    fim['process'] = scalar(mapping(audit.get('process')).get('name'), 1024)
    fim['diff'] = scalar(syscheck.get('diff'), 8000)
    assessment = {key: scalar(check.get(key), 4000 if key in ('remediation', 'rationale', 'description') else 500)
        for key in ('title', 'description', 'rationale', 'remediation', 'reason', 'result')}
    assessment['scan_id'] = scalar(sca.get('scan_id'), 80)
    mitre = mapping(rule.get('mitre'))
    ids = mitre.get('id') if isinstance(mitre.get('id'), list) else []
    names = mitre.get('technique') if isinstance(mitre.get('technique'), list) else []
    techniques = {}
    for index, code in enumerate(ids[:32]):
        if isinstance(code, str) and re.fullmatch(r'T\d{4}(?:\.\d{3})?', code):
            techniques[code] = scalar(names[index]) if len(names) == len(ids) else ''
    if re.fullmatch(r'T\d{4}(?:\.\d{3})?', technique or ''):
        techniques.setdefault(technique, '')
    tactics = list(dict.fromkeys(scalar(value, 100) for value in mitre.get('tactic', [])[:20]
        if isinstance(value, str) and value.strip())) if isinstance(mitre.get('tactic'), list) else []
    return {'fields': {
        'is_fim': bool(syscheck) or category == 'file_integrity', 'fim_path': fim['path'],
        'fim_change': scalar(syscheck.get('event'), 40) or ('modified' if syscheck else ''),
        'is_sca': is_sca, 'sca_policy': scalar(policy or sca.get('policy_name')),
        'sca_check': scalar(check.get('id'), 80), 'sca_title': scalar(check.get('title'), 500),
        'sca_result': result if result in ('passed', 'failed', 'not_applicable') else 'unknown' if is_sca else '',
        'details': {'fim': fim, 'sca': assessment, 'source_truncated': source.get('_retained_source_truncated') is True},
    }, 'techniques': techniques, 'tactics': tactics}


def project_events(events, facts=None):
    """Caller holds the transaction/record locks; one projection per observation."""
    analyses, techniques, tactics = [], [], []
    for index, event in enumerate(events):
        if facts is None:
            raw = mapping(event.raw)
            source = {**mapping(raw.get('source')), '_retained_source_truncated': raw.get('source_truncated') is True}
            fact = extract_analysis(source, category=event.category, technique=event.technique)
        else:
            fact = facts[index]
        analyses.append(EventAnalysis(event=event, **fact['fields']))
        techniques.extend(EventTechnique(event=event, code=code, name=name) for code, name in fact['techniques'].items())
        tactics.extend(EventTactic(event=event, name=name) for name in fact['tactics'])
    EventAnalysis.objects.bulk_create(analyses, batch_size=200)
    EventTechnique.objects.bulk_create(techniques, batch_size=200)
    EventTactic.objects.bulk_create(tactics, batch_size=200)
    return len(analyses)


@transaction.atomic
def backfill_analysis(tenant, *, batch_size=500):
    events = list(SecurityEvent.objects.select_for_update().filter(tenant=tenant, analysis__isnull=True)
        .order_by('-timestamp', 'id')[:max(1, min(batch_size, 1000))])
    return project_events(events)
