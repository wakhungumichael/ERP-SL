"""AFA-ready report snapshots built entirely from tenant-scoped ERP data."""
import hashlib
import json
import logging
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from Platform_Core.audit import log_business_event
from .models import (Endpoint, SecurityEvent, SecurityAlert, Incident, EventTechnique, SecurityControl,
    VulnerabilityFinding, WazuhConnection, WazuhSyncSchedule, WazuhImportCheckpoint,
    WazuhVulnerabilityState, SecurityReportRun, ScaPolicy, ScaCheck, ScaSyncState,
    BehaviorFinding, ThreatMatch, ResponsePlan, ResponseTask, ResponseApproval, TrainingAttempt)


class ReportError(Exception):
    pass


TEMPLATES = {
    'executive': {'title': 'Management security briefing', 'audience': 'Management and ICT leadership',
        'description': 'Security activity, current exposure, collection confidence and prioritized management actions.',
        'permissions': ['view_securityevent', 'view_securityalert', 'view_incident', 'view_endpoint', 'view_vulnerabilityfinding']},
    'soc': {'title': 'SOC operations review', 'audience': 'SOC analysts and ICT operations',
        'description': 'Detection trends, priority alerts, affected endpoints and investigation workload.',
        'permissions': ['view_securityevent', 'view_securityalert', 'view_incident', 'view_endpoint']},
    'vulnerabilities': {'title': 'Vulnerability and remediation plan', 'audience': 'ICT owners and patch coordinators',
        'description': 'Affected packages, critical CVEs, overdue work, unassigned findings and documented risk acceptance.',
        'permissions': ['view_vulnerabilityfinding', 'view_endpoint']},
    'inventory': {'title': 'Endpoint monitoring coverage', 'audience': 'ICT infrastructure and management',
        'description': 'Observed inventory, connectivity, operating systems, agent versions and stale source snapshots.',
        'permissions': ['view_endpoint']},
    'incidents': {'title': 'Incident and investigation review', 'audience': 'SOC, ICT management and internal review',
        'description': 'Case workload, lifecycle stages, unresolved cases and recent investigation activity.',
        'permissions': ['view_incident', 'view_endpoint']},
    'controls': {'title': 'Configuration and file integrity watch', 'audience': 'SOC, system owners and internal review',
        'description': 'Failed assessment alerts and file changes with evidence references; no inferred compliance score.',
        'permissions': ['view_securityevent', 'view_endpoint']},
    'mitre': {'title': 'Observed MITRE technique review', 'audience': 'SOC and detection engineering',
        'description': 'Observed techniques, affected endpoints and the limits of collected detection evidence.',
        'permissions': ['view_securityevent', 'view_endpoint']},
    'governance': {'title': 'Security assurance and control review', 'audience': 'Management and internal audit',
        'description': 'Documented control reviews, evidence gaps, ownership and collection confidence.',
        'permissions': ['view_securitycontrol', 'view_endpoint']},
    'sca': {'title': 'Current configuration assessment', 'audience': 'System owners, SOC and internal audit',
        'description': 'Complete stored source policy results, failed checks, scan dates and remediation guidance.',
        'permissions': ['view_scapolicy', 'view_endpoint']},
    'behavior': {'title': 'Behavior investigation review', 'audience': 'SOC and ICT operations',
        'description': 'Explainable comparison findings, baseline limitations and analyst review workload.',
        'permissions': ['view_behaviorfinding', 'view_securityevent', 'view_endpoint']},
    'intelligence': {'title': 'Threat intelligence match review', 'audience': 'SOC and internal review',
        'description': 'Exact indicator matches, provenance, confidence and documented review stages.',
        'permissions': ['view_threatindicator', 'view_threatmatch', 'view_securityevent', 'view_endpoint']},
    'response': {'title': 'Response coordination review', 'audience': 'Incident leads and ICT management',
        'description': 'Response plan approval, assigned actions, due dates and completion evidence.',
        'permissions': ['view_responseplan', 'view_responsetask', 'view_incident', 'view_endpoint']},
    'training': {'title': 'Security training assessment review', 'audience': 'Training coordinators and management',
        'description': 'Organization knowledge-check completion and scores, with assessment version and synthetic scope.',
        'permissions': ['view_trainingattempt', 'view_all_trainingattempt', 'view_endpoint']},
}

SCOPE_FIELDS = ('agent_id', 'department', 'group')
SECTION_CAP = 100


def check_configuration(template, days, filters):
    if template not in TEMPLATES or type(days) is not int or not 1 <= days <= 90:
        raise ReportError('Choose an available report template and a period from 1 to 90 days.')
    if (not isinstance(filters, dict) or set(filters)-set(SCOPE_FIELDS)
            or any(not isinstance(value, str) or len(value) > 255 for value in filters.values())):
        raise ReportError('Use only endpoint, department and endpoint-group scope filters.')
    if template in ('governance', 'training') and any(filters.values()):
        raise ReportError('Control and training reviews are organization-wide. Remove endpoint scope filters for this template.')


def serial(value):
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value if value is not None else ''


def section(key, title, qs, columns, fields, *, link='', cap=SECTION_CAP, explanation=''):
    total = qs.count()
    return {'key': key, 'title': title, 'columns': columns, 'rows': [[serial(value) for value in row]
        for row in qs.values_list(*fields)[:cap]], 'total': total, 'included': min(total, cap),
        'link': link, 'explanation': explanation}


def grouped(qs, field, label, key, title, link=''):
    rows = qs.order_by().values(field).annotate(records=Count('pk')).order_by('-records', field)
    return section(key, title, rows, [label, 'Records'], [field, 'records'], link=link, cap=20)


def compile_report(report, actor, *, now=None):
    check_configuration(report.template, report.period_days, report.filters)
    now = now or timezone.now()
    start, previous_start = now-timedelta(days=report.period_days), now-timedelta(days=report.period_days*2)
    today = now.astimezone(ZoneInfo('Africa/Nairobi')).date()
    synthetic, tenant = report.is_synthetic, report.tenant
    source = 'simulation' if synthetic else 'wazuh'
    endpoints = Endpoint.objects.filter(tenant=tenant, is_synthetic=synthetic)
    for name, value in report.filters.items():
        if not value:
            continue
        endpoints = endpoints.filter(**({'endpoint_groups__name': value, 'endpoint_groups__tenant': tenant,
            'endpoint_groups__is_synthetic': synthetic} if name == 'group' else {name: value}))
    endpoints = endpoints.distinct()
    inventory = endpoints if synthetic else endpoints.filter(provider='wazuh', inventory_present=True)
    events = SecurityEvent.objects.filter(tenant=tenant, is_synthetic=synthetic, endpoint__in=endpoints)
    alerts = SecurityAlert.objects.filter(tenant=tenant, is_synthetic=synthetic, endpoint__in=endpoints)
    incidents = Incident.objects.filter(tenant=tenant, is_synthetic=synthetic, alert__endpoint__in=endpoints)
    findings = VulnerabilityFinding.objects.filter(tenant=tenant, is_synthetic=synthetic, endpoint__in=endpoints)
    current_connection = WazuhConnection.objects.filter(tenant=tenant, is_active=True).first() if not synthetic else None
    if current_connection:
        findings = findings.filter(provider='wazuh', source_namespace=current_connection.source_namespace)
    period_events = events.filter(timestamp__gte=start, timestamp__lt=now)
    period_alerts = alerts.filter(created_at__gte=start, created_at__lt=now)
    period_incidents = incidents.filter(created_at__gte=start, created_at__lt=now)
    opened = findings.filter(status='open')
    casework = incidents.exclude(status__in=['resolved', 'closed'])
    active_alerts = alerts.exclude(status='dismissed')
    metrics, sections, summary, actions = [], [], [], []

    def metric(key, label, value, *, previous=None, scope='Current stored state'):
        metrics.append({'key': key, 'label': label, 'value': value, 'previous': previous,
            'change': value-previous if previous is not None else None, 'scope': scope})

    def period_metric(key, label, qs, field):
        metric(key, label, qs.filter(**{field+'__gte': start, field+'__lt': now}).count(),
            previous=qs.filter(**{field+'__gte': previous_start, field+'__lt': start}).count(), scope='Reporting period')

    def action(priority, area, task, count, link):
        if count:
            actions.append([priority, area, task, count, link])

    states = WazuhVulnerabilityState.objects.filter(endpoint__in=inventory)
    if current_connection:
        states = states.filter(source_namespace=current_connection.source_namespace,
            index_pattern=current_connection.vulnerability_index_pattern)
    inventory_count = inventory.count()
    collected = states.filter(synced_at__isnull=False).count() if not synthetic else 0
    checkpoint = WazuhImportCheckpoint.objects.filter(tenant=tenant)
    if current_connection:
        checkpoint = checkpoint.filter(source_namespace=current_connection.source_namespace)
    cursor = checkpoint.aggregate(value=Max('last_successful_end'))['value'] if not synthetic else None
    schedule = WazuhSyncSchedule.objects.filter(tenant=tenant).first() if not synthetic else None
    coverage = {'inventory_endpoints': inventory_count, 'inventory_at': serial(current_connection.inventory_synced_at) if current_connection else '',
        'vulnerability_endpoints': collected, 'latest_vulnerability_snapshot': serial(states.aggregate(value=Max('synced_at'))['value']) if not synthetic else '',
        'oldest_vulnerability_snapshot': serial(states.aggregate(value=Min('synced_at'))['value']) if not synthetic else '',
        'failed_vulnerability_endpoints': states.filter(status='failed').count() if not synthetic else 0,
        'alert_checkpoint': serial(cursor), 'alert_lag_seconds': max(0, int((now-cursor).total_seconds())) if cursor else None,
        'automatic_ingestion': schedule.status if schedule else 'not_configured',
        'last_alert_import': serial(schedule.last_success_at) if schedule else ''}
    limitations = [
        'Training records are fictional and isolated from imported security engine observations.' if synthetic else
            'Imported observations require analyst review and do not confirm a breach. Complete source evidence remains in security engine.',
        'Period metrics compare equal rolling windows. Inventory, vulnerabilities, open workload and controls describe current stored state at generation, not historical state at the period end.',
        'Collection coverage refers to the observed inventory, not an independently verified total asset population.',
        'Each archived detail table includes at most 100 rows; grouped tables include at most 20 groups. Totals use the full scoped query. Use the linked registers for further evidence.',
        'This report is evidence for internal review; it does not certify legal, regulatory or standards compliance. No endpoint containment or patch action is performed by report generation.',
    ]
    if not synthetic and (not cursor or coverage['alert_lag_seconds'] > 300):
        summary.append('Alert collection is incomplete or behind the current time. Interpret period totals alongside the collection checkpoint.')
    if not synthetic and not coverage['inventory_at']:
        summary.append('A current Manager inventory timestamp is unavailable; asset coverage and connectivity require verification.')

    if report.template in ('executive', 'soc'):
        period_metric('events', 'Security observations', events, 'timestamp')
        period_metric('new_alerts', 'New ERP alerts', alerts, 'created_at')
        period_metric('new_incidents', 'New investigations', incidents, 'created_at')
        metric('priority_alerts', 'Active high / critical alerts', active_alerts.filter(severity__in=['critical', 'high']).count())
        metric('open_incidents', 'Open investigations', casework.count())
        sections.append(grouped(period_events, 'severity', 'Severity', 'severity', 'Observation severity', '/siem/events'))
        sections.append(grouped(period_events, 'category', 'Category', 'categories', 'Detection categories', '/siem/events'))
        sections.append(grouped(period_events, 'endpoint__hostname', 'Endpoint', 'hosts', 'Most observed endpoints', '/siem/endpoints'))
        sections.append(section('alerts', 'Current priority alerts', active_alerts.filter(severity__in=['critical', 'high']).order_by('-created_at'),
            ['Title', 'Endpoint', 'Severity', 'Status', 'Created'], ['title', 'endpoint__hostname', 'severity', 'status', 'created_at'], link='/siem/alerts',
        cap=5 if report.template == 'executive' else SECTION_CAP))
        action('High', 'SOC', 'Review active high and critical alerts against their evidence.', metrics[-2]['value'], '/siem/alerts')
        action('High', 'Investigations', 'Review open investigations and document the next action.', casework.count(), '/siem/incidents')
        summary.append(f'The period contains {metrics[0]["value"]:,} observations and {metrics[1]["value"]:,} new ERP alerts; {casework.count():,} investigations remain open in the selected scope.')

    if report.template in ('executive', 'vulnerabilities'):
        critical = opened.filter(severity='critical')
        overdue = opened.filter(due_date__lt=today).exclude(remediation_status='risk_accepted')
        unassigned = opened.filter(assigned_to__isnull=True).exclude(remediation_status='risk_accepted')
        metric('open_findings', 'Open package findings', opened.count())
        metric('critical_findings', 'Open critical package findings', critical.count())
        metric('unique_cves', 'Distinct open vulnerability references', opened.order_by().values('reference').distinct().count())
        metric('overdue', 'Overdue remediation findings', overdue.count())
        metric('unassigned', 'Unassigned remediation findings', unassigned.count())
        metric('risk_accepted', 'Open findings with risk accepted', opened.filter(remediation_status='risk_accepted').count())
        metric('unknown_severity', 'Open findings with unknown severity', opened.filter(severity='unknown').count())
        sections.append(grouped(opened, 'severity', 'Severity', 'exposure', 'Current vulnerability exposure', '/siem/vulnerabilities'))
        sections.append(grouped(opened, 'endpoint__hostname', 'Endpoint', 'vulnerable_hosts', 'Endpoints with most open package findings', '/siem/vulnerabilities'))
        sections.append(section('remediation', 'Remediation work requiring review', opened.exclude(remediation_status='risk_accepted').order_by('due_date', '-cvss_score', 'id'),
            ['Finding', 'Endpoint', 'Software', 'Version', 'Severity', 'Owner', 'Due', 'Stage'],
            ['reference', 'endpoint__hostname', 'software', 'package_version', 'severity', 'assigned_to__username', 'due_date', 'remediation_status'], link='/siem/vulnerabilities',
            cap=5 if report.template == 'executive' else SECTION_CAP))
        action('Critical', 'Patching', 'Triage critical package findings and agree an approved patch plan.', critical.count(), '/siem/vulnerabilities')
        action('High', 'Ownership', 'Assign remediation owners and dates to outstanding findings.', unassigned.count(), '/siem/vulnerabilities')
        action('High', 'Remediation', 'Review overdue patch actions with the responsible ICT owners.', overdue.count(), '/siem/vulnerabilities')
        summary.append(f'{opened.count():,} open package findings are retained from {collected:,} collected endpoints out of {inventory_count:,} observed endpoints. Counts are package findings, not unique CVEs or confirmed exploits.')

    if report.template in ('executive', 'inventory'):
        metric('endpoints', 'Observed inventory endpoints', inventory_count)
        metric('disconnected', 'Reported disconnected endpoints', inventory.filter(status='disconnected').count())
        metric('unknown_connectivity', 'Endpoints with unknown connectivity', inventory.filter(status='unknown').count())
        metric('collected_endpoints', 'Endpoints with vulnerability snapshots', collected)
        sections.append(grouped(inventory, 'status', 'Connectivity', 'connectivity', 'Stored endpoint connectivity', '/siem/endpoints'))
        if report.template == 'inventory':
            sections.append(grouped(inventory, 'operating_system', 'Operating system', 'systems', 'Operating systems', '/siem/endpoints'))
            sections.append(grouped(inventory, 'agent_version', 'Agent version', 'versions', 'Reported agent versions', '/siem/endpoints'))
            sections.append(section('inventory', 'Endpoint inventory', inventory.order_by('hostname', 'id'),
                ['Endpoint', 'Agent', 'Department', 'Operating system', 'Status', 'Last keep-alive'],
                ['hostname', 'agent_id', 'department', 'operating_system', 'status', 'last_keep_alive'], link='/siem/endpoints'))
        action('Medium', 'Monitoring', 'Verify disconnected endpoints and their expected operating state.', inventory.filter(status='disconnected').count(), '/siem/endpoints')

    if report.template == 'incidents':
        period_metric('new_incidents', 'Investigations opened in period', incidents, 'created_at')
        metric('open_incidents', 'Current open investigations', casework.count())
        metric('critical_incidents', 'Current critical investigations', casework.filter(severity='critical').count())
        metric('inactive_cases', 'Open investigations unchanged for seven days', casework.filter(updated_at__lt=now-timedelta(days=7)).count())
        sections.append(grouped(incidents, 'status', 'Lifecycle stage', 'case_stages', 'Current case workload', '/siem/incidents'))
        sections.append(section('casework', 'Open investigations', casework.order_by('updated_at', 'id'),
            ['Investigation', 'Endpoint', 'Severity', 'Stage', 'Opened', 'Updated'],
            ['title', 'alert__endpoint__hostname', 'severity', 'status', 'created_at', 'updated_at'], link='/siem/incidents'))
        summary.append('Case stages are ERP investigation decisions. An alert or case does not establish a confirmed security incident without analyst validation.')

    if report.template == 'controls':
        sca = period_events.filter(analysis__is_sca=True)
        fim = period_events.filter(analysis__is_fim=True)
        metric('failed_sca', 'Failed SCA assessment observations', sca.filter(analysis__sca_result='failed').count(), scope='Reporting period')
        metric('fim_changes', 'File integrity observations', fim.count(), scope='Reporting period')
        metric('unknown_sca', 'SCA observations with unknown result', sca.filter(analysis__sca_result='unknown').count(), scope='Reporting period')
        sections.append(grouped(sca, 'analysis__sca_result', 'Reported result', 'assessment_results', 'Assessment alert results', '/siem/sca'))
        sections.append(section('failed_checks', 'Failed assessment evidence', sca.filter(analysis__sca_result='failed').order_by('-timestamp', 'id'),
            ['Observed', 'Endpoint', 'Policy', 'Check', 'Result'],
            ['timestamp', 'endpoint__hostname', 'analysis__sca_policy', 'analysis__sca_title', 'analysis__sca_result'], link='/siem/sca'))
        sections.append(section('file_changes', 'File integrity evidence', fim.order_by('-timestamp', 'id'),
            ['Observed', 'Endpoint', 'Path', 'Change'], ['timestamp', 'endpoint__hostname', 'analysis__fim_path', 'analysis__fim_change'], link='/siem/fim'))
        limitations.append('SCA alerts are assessment history. They do not supply all current checks, policies or an organization-wide compliance score.')

    if report.template == 'mitre':
        techniques = EventTechnique.objects.filter(event__in=period_events).values('code').annotate(
            name=Max('name'), observations=Count('event_id', distinct=True), hosts=Count('event__endpoint_id', distinct=True)).order_by('-observations', 'code')
        metric('techniques', 'Distinct observed techniques', techniques.count(), scope='Reporting period')
        metric('mapped_events', 'Observations with technique mappings', period_events.filter(analysis_techniques__isnull=False).distinct().count(), scope='Reporting period')
        sections.append(section('techniques', 'Observed technique evidence', techniques,
            ['Technique', 'Reported name', 'Observations', 'Endpoints'], ['code', 'name', 'observations', 'hosts'], link='/siem/mitre'))
        limitations.append('Observed MITRE mappings do not demonstrate complete detection coverage, preventability or effectiveness against every technique.')

    if report.template == 'governance':
        controls = SecurityControl.objects.filter(tenant=tenant, is_synthetic=synthetic)
        metric('documented_controls', 'Documented control records', controls.count())
        metric('reviewed_effective', 'Controls manually recorded effective', controls.filter(status='effective').count())
        metric('control_gaps', 'Controls with recorded gaps', controls.filter(status='gap').count())
        metric('control_reviews_due', 'Controls with overdue review dates', controls.filter(review_due__lt=today).count())
        sections.append(grouped(controls, 'status', 'Recorded status', 'control_status', 'Manually reviewed controls', '/siem/governance'))
        sections.append(section('controls', 'Control ownership and review register', controls.order_by('review_due', 'code'),
            ['Control', 'Title', 'Framework', 'Recorded status', 'Owner', 'Review due'],
            ['code', 'title', 'framework', 'status', 'owner__username', 'review_due'], link='/siem/governance'))
        summary.append('Control statuses reflect documented human reviews. Unassessed controls remain unassessed; source alerts do not automatically certify a control as effective.')

    if report.template == 'sca':
        policies = ScaPolicy.objects.filter(tenant=tenant, is_synthetic=synthetic, endpoint__in=inventory)
        if current_connection:
            policies = policies.filter(source_namespace=current_connection.source_namespace)
        checks = ScaCheck.objects.filter(policy__in=policies)
        metric('sca_endpoints', 'Endpoints with collected assessment policies', policies.values('endpoint_id').distinct().count())
        metric('sca_policies', 'Collected policy assessments', policies.count())
        metric('sca_checks', 'Checks in complete stored policy snapshots', checks.count())
        metric('sca_failed', 'Failed configuration checks', checks.filter(result='failed').count())
        metric('sca_not_applicable', 'Source checks marked not applicable', checks.filter(result='not_applicable').count())
        sections.append(section('policies', 'Current source policy results', policies.order_by('endpoint__hostname', 'name'),
            ['Endpoint', 'Policy', 'Passed', 'Failed', 'N/A', 'Source score %', 'Scan completed', 'ERP collected'],
            ['endpoint__hostname', 'name', 'passed', 'failed', 'invalid', 'score', 'end_scan', 'synced_at'], link='/siem/sca'))
        sections.append(section('failed_checks', 'Failed configuration checks and source guidance', checks.filter(result='failed').order_by('policy__endpoint__hostname', 'check_id'),
            ['Endpoint', 'Policy', 'Check', 'Assessment', 'Source remediation guidance'],
            ['policy__endpoint__hostname', 'policy__name', 'check_id', 'title', 'remediation'], link='/siem/sca'))
        summary.append('Each included policy passed complete-row and source scan consistency checks. Policy scores are reported by security engine and do not certify organization-wide compliance. Review coverage and scan age before relying on the results.')
        limitations.append('Current SCA snapshots are separate from assessment alert history. Endpoints without a completed, collected policy remain an evidence gap. Remediation guidance is source text for the approved change process; the ERP executes no commands.')

    if report.template == 'behavior':
        compared = BehaviorFinding.objects.filter(tenant=tenant, is_synthetic=synthetic, endpoint__in=endpoints)
        metric('behavior_workload', 'Current unreviewed comparison findings', compared.filter(status='new').count())
        period_metric('behavior_new', 'Comparison findings created in period', compared, 'created_at')
        sections.append(section('behavior', 'Behavior comparison and review register', compared.order_by('-created_at', 'id'),
            ['Endpoint', 'Identity', 'Review cue', 'Observation hour', 'Status', 'Method and limits'],
            ['endpoint__hostname', 'principal', 'title', 'window_start', 'status', 'explanation'], link='/siem/hunting'))
        limitations.append('Behavior review uses deterministic comparisons with minimum baseline requirements. It is not AI. Collection gaps, proxies and approved changes can explain deviations; findings require analyst validation.')

    if report.template == 'intelligence':
        matched = ThreatMatch.objects.filter(tenant=tenant, is_synthetic=synthetic, event__in=period_events)
        metric('indicator_matches', 'Exact matches against period observations', matched.count(), scope='Reporting period')
        metric('unreviewed_matches', 'Unreviewed matches in selected period', matched.filter(status='new').count(), scope='Reporting period')
        sections.append(section('indicator_matches', 'Exact evidence matches', matched.order_by('-event__timestamp', 'id'),
            ['Endpoint', 'Observed', 'Indicator type', 'Value', 'Recorded provenance', 'Confidence', 'Review stage'],
            ['event__endpoint__hostname', 'event__timestamp', 'indicator_snapshot__kind', 'indicator_snapshot__value',
                'indicator_snapshot__provenance', 'indicator_snapshot__confidence', 'status'], link='/siem/intelligence'))
        limitations.append('Matches cover reported source IPs and retained before/after SHA256 fields only. Provenance and confidence were recorded when the match was created. An exact match does not establish malicious intent; external feeds are not configured.')

    if report.template == 'response':
        plans = ResponsePlan.objects.filter(tenant=tenant, is_synthetic=synthetic, incident__in=incidents)
        tasks = ResponseTask.objects.filter(plan__in=plans)
        approvals = ResponseApproval.objects.filter(plan__in=plans)
        metric('active_plans', 'Current active response plans', plans.exclude(status__in=['completed', 'cancelled']).count())
        metric('awaiting_approval', 'Draft plans awaiting independent approval', plans.filter(status='draft').count())
        metric('pending_workflow_reviews', 'Current submissions pending ERP Workflow review', approvals.filter(status='pending').count())
        metric('overdue_tasks', 'Overdue steps in approved active plans', tasks.filter(plan__status__in=['approved', 'running'], due_date__lt=today).exclude(status='completed').count())
        sections.append(section('response_steps', 'Response ownership and completion register', tasks.order_by('plan__created_at', 'position'),
            ['Plan', 'Plan stage', 'Step', 'Owner', 'Due', 'Status', 'Completion evidence'],
            ['plan__title', 'plan__status', 'title', 'owner__username', 'due_date', 'status', 'completion_evidence'], link='/siem/response'))
        sections.append(section('response_approvals', 'ERP Workflow response submissions in reporting period',
            approvals.filter(created_at__gte=start, created_at__lt=now).order_by('-created_at', '-id'),
            ['Plan', 'Review status', 'Reviewer', 'Submitted by', 'Submitted', 'Decided', 'Snapshot SHA-256'],
            ['plan__title', 'status', 'reviewer__username', 'submitted_by__username', 'created_at', 'decided_at', 'snapshot_sha256'],
            link='/workflows/approvals'))
        limitations.append('Playbook completion records human decisions and supplied evidence. The ERP sends no endpoint commands. A completed checklist alone does not establish successful containment or recovery.')

    if report.template == 'training':
        if not synthetic:
            summary.append('Training assessments are synthetic. Select the simulation source to report organization training completion; live endpoint observations are not training assessments.')
        attempts = TrainingAttempt.objects.filter(tenant=tenant, is_synthetic=synthetic, created_at__gte=start, created_at__lt=now)
        metric('training_attempts', 'Knowledge-check attempts in period', attempts.count(), scope='Reporting period')
        metric('training_participants', 'Distinct assessed participants in period', attempts.exclude(participant__isnull=True).values('participant_id').distinct().count(), scope='Reporting period')
        metric('training_passed', 'Attempts meeting the assessment pass threshold', attempts.filter(passed=True).count(), scope='Reporting period')
        sections.append(section('assessments', 'Versioned knowledge-check results', attempts.order_by('-created_at', 'id'),
            ['Participant', 'Assessment', 'Version', 'Earned', 'Possible', 'Passed', 'Completed'],
            ['participant__username', 'scenario', 'version', 'earned', 'possible', 'passed', 'created_at'], link='/siem/training'))
        limitations.append('Knowledge-check scores describe submitted assessment answers. They do not certify incident-response proficiency or independent practical performance. Repeated attempts count separately.')

    if not summary:
        summary.append('Review the scoped records together with the collection timestamps and evidence limitations below.')
    if report.template == 'executive':
        for item in sections:
            item['rows'] = item['rows'][:5]
            item['included'] = len(item['rows'])
        limitations.append('The management briefing presents five rows per detail or grouped table. Full scoped totals remain visible; use the specialist reports and live registers for detailed evidence.')
    if actions:
        actions.sort(key=lambda row: {'Critical': 0, 'High': 1, 'Medium': 2}.get(row[0], 3))
        sections.insert(0, {'key': 'actions', 'title': 'Recommended management actions',
            'columns': ['Priority', 'Area', 'Recommended action', 'Affected records', 'Workspace'],
            'rows': actions, 'total': len(actions), 'included': len(actions), 'link': '',
            'explanation': 'Recommendations are derived from recorded counts. Assign owners and dates in the linked investigation or remediation workspace.'})
    trend = []
    if report.template in ('executive', 'soc'):
        trend = [{'date': str(row['day']), 'observations': row['records']} for row in period_events.order_by()
            .annotate(day=TruncDate('timestamp', tzinfo=ZoneInfo('Africa/Nairobi'))).values('day').annotate(records=Count('id')).order_by('day')]
    result = {'schema_version': 1, 'title': report.name, 'template': report.template,
        'template_title': TEMPLATES[report.template]['title'], 'audience': TEMPLATES[report.template]['audience'],
        'organization': {'name': tenant.name, 'code': tenant.code}, 'source': source, 'generated_at': now.isoformat(),
        'prepared_by': actor.get_full_name() or actor.username, 'period': {'start': start.isoformat(), 'end': now.isoformat(),
            'days': report.period_days, 'timezone': 'Africa/Nairobi'}, 'filters': report.filters,
        'metrics': metrics, 'summary': summary, 'coverage': coverage, 'sections': sections, 'trend': trend, 'limitations': limitations}
    if len(json.dumps(result).encode()) > 2*1024*1024:
        raise ReportError('The report exceeds its safe archive size. Narrow the scope.')
    return result


def finish_run(run, report, actor):
    try:
        payload = compile_report(report, actor)
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        with transaction.atomic():
            current = SecurityReportRun.objects.select_for_update().get(pk=run.pk)
            if current.status == 'ready':
                return current
            current.payload, current.digest = payload, digest
            current.status, current.finished_at, current.message = 'ready', timezone.now(), 'Report snapshot archived.'
            current.save(update_fields=['payload', 'digest', 'status', 'finished_at', 'message'])
            log_business_event(event_group='siem', event_type='siem.report.archived', tenant=report.tenant,
                actor=actor, obj=current, metadata={'template': report.template, 'source': payload['source'], 'digest': digest},
                note='Tenant-scoped report snapshot generated from local ERP data.')
        return current
    except Exception as error:
        if not isinstance(error, ReportError):
            # No payload or source exception text: diagnostics identify the code location only.
            logging.getLogger(__name__).error('Security report compilation failed: %s', type(error).__name__)
        SecurityReportRun.objects.filter(pk=run.pk).exclude(status='ready').update(status='failed', finished_at=timezone.now(),
            message=str(error) if isinstance(error, ReportError) else 'Report generation failed. Check local worker logs and source configuration.')
        if isinstance(error, ReportError):
            raise
        raise ReportError('Report generation failed. Existing archived reports were preserved.') from None
