import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

SEVERITIES = [(s, s.title()) for s in ("critical", "high", "medium", "low", "informational")]
INCIDENT_STATES = [(s, s.replace("_", " ").title()) for s in (
    "new", "triage", "under_investigation", "containment", "eradication", "recovery", "resolved", "closed")]


class TenantRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    is_synthetic = models.BooleanField(default=True, editable=False)

    class Meta:
        abstract = True


class Endpoint(TenantRecord):
    agent_id = models.CharField(max_length=80)
    hostname = models.CharField(max_length=180)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    operating_system = models.CharField(max_length=120)
    department = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=20, choices=[(s, s.title()) for s in ("active", "disconnected", "pending", "never_connected", "unknown")])
    last_seen = models.DateTimeField(default=timezone.now)
    provider = models.CharField(max_length=30, default="simulation")
    agent_version = models.CharField(max_length=80, blank=True)
    cluster_node = models.CharField(max_length=120, blank=True)
    registered_at = models.DateTimeField(null=True, blank=True)
    last_keep_alive = models.DateTimeField(null=True, blank=True)
    inventory_synced_at = models.DateTimeField(null=True, blank=True)
    inventory_present = models.BooleanField(default=True)

    class Meta:
        ordering = ["hostname"]
        constraints = [models.UniqueConstraint(fields=["tenant", "provider", "agent_id"], name="siem_endpoint_identity")]
        indexes = [models.Index(fields=["tenant", "status"])]


class EndpointGroup(TenantRecord):
    name = models.CharField(max_length=255)
    provider = models.CharField(max_length=30, default="wazuh")
    endpoints = models.ManyToManyField(Endpoint, related_name="endpoint_groups")
    manager_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["tenant", "provider", "name"], name="siem_endpoint_group_name")]


class DetectionRule(TenantRecord):
    code = models.CharField(max_length=80)
    name = models.CharField(max_length=180)
    category = models.CharField(max_length=80)
    severity = models.CharField(max_length=20, choices=SEVERITIES)
    threshold = models.PositiveIntegerField(default=1)
    window_minutes = models.PositiveIntegerField(default=15)
    technique = models.CharField(max_length=20, blank=True)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["tenant", "code"], name="siem_rule_code")]


class SecurityEvent(TenantRecord):
    timestamp = models.DateTimeField(default=timezone.now)
    provider = models.CharField(max_length=30, default="simulation")
    source_id = models.CharField(max_length=180)
    endpoint = models.ForeignKey(Endpoint, on_delete=models.PROTECT, related_name="events")
    category = models.CharField(max_length=80)
    action = models.CharField(max_length=120)
    description = models.CharField(max_length=500)
    severity = models.CharField(max_length=20, choices=SEVERITIES)
    username = models.CharField(max_length=120, blank=True)
    source_ip = models.GenericIPAddressField(null=True, blank=True)
    technique = models.CharField(max_length=20, blank=True)
    raw = models.JSONField(default=dict)

    class Meta:
        ordering = ["-timestamp", "-id"]
        constraints = [models.UniqueConstraint(fields=["tenant", "provider", "source_id"], name="siem_event_source_identity")]
        indexes = [models.Index(fields=["tenant", "timestamp"]), models.Index(fields=["tenant", "severity", "timestamp"])]


class EventAnalysis(models.Model):
    event = models.OneToOneField(SecurityEvent, primary_key=True, on_delete=models.CASCADE, related_name='analysis')
    is_fim = models.BooleanField(default=False)
    fim_path = models.CharField(max_length=1024, blank=True)
    fim_change = models.CharField(max_length=40, blank=True)
    is_sca = models.BooleanField(default=False)
    sca_policy = models.CharField(max_length=255, blank=True)
    sca_check = models.CharField(max_length=80, blank=True)
    sca_title = models.CharField(max_length=500, blank=True)
    sca_result = models.CharField(max_length=30, blank=True)
    details = models.JSONField(default=dict)


class EventTechnique(models.Model):
    event = models.ForeignKey(SecurityEvent, on_delete=models.CASCADE, related_name='analysis_techniques')
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['event', 'code'], name='siem_event_technique')]
        indexes = [models.Index(fields=['code'])]


class EventTactic(models.Model):
    event = models.ForeignKey(SecurityEvent, on_delete=models.CASCADE, related_name='analysis_tactics')
    name = models.CharField(max_length=100)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['event', 'name'], name='siem_event_tactic')]


class SecurityAlert(TenantRecord):
    rule = models.ForeignKey(DetectionRule, on_delete=models.PROTECT)
    endpoint = models.ForeignKey(Endpoint, on_delete=models.PROTECT)
    title = models.CharField(max_length=250)
    severity = models.CharField(max_length=20, choices=SEVERITIES)
    status = models.CharField(max_length=20, default="new", choices=[(s, s.title()) for s in ("new", "investigating", "dismissed", "escalated")])
    evidence = models.ManyToManyField(SecurityEvent, related_name="alerts")
    explanation = models.TextField()
    dedup_key = models.CharField(max_length=64)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "dedup_key"], name="siem_alert_dedup")]


class Incident(TenantRecord):
    title = models.CharField(max_length=250)
    severity = models.CharField(max_length=20, choices=SEVERITIES)
    status = models.CharField(max_length=30, choices=INCIDENT_STATES, default="new")
    alert = models.OneToOneField(SecurityAlert, on_delete=models.PROTECT, related_name="incident")
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ["-updated_at"]


class IncidentNote(TenantRecord):
    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    text = models.TextField()
    from_status = models.CharField(max_length=30, blank=True)
    to_status = models.CharField(max_length=30, blank=True)

    class Meta:
        ordering = ["created_at"]


class VulnerabilityFinding(TenantRecord):
    endpoint = models.ForeignKey(Endpoint, on_delete=models.PROTECT, related_name="findings")
    reference = models.CharField(max_length=80)
    software = models.CharField(max_length=180)
    severity = models.CharField(max_length=20, choices=SEVERITIES + [('unknown', 'Unknown')])
    status = models.CharField(max_length=20, default="open", choices=[("open", "Open"), ("resolved", "Resolved")])
    recommendation = models.CharField(max_length=500)
    provider = models.CharField(max_length=30, default='simulation')
    source_id = models.CharField(max_length=64, blank=True)
    source_namespace = models.UUIDField(null=True, blank=True)
    package_version = models.CharField(max_length=255, blank=True)
    package_architecture = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    cvss_score = models.FloatField(null=True, blank=True)
    detected_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    under_evaluation = models.BooleanField(default=False)
    reference_url = models.URLField(max_length=500, blank=True)
    source_synced_at = models.DateTimeField(null=True, blank=True)
    resolution_reason = models.CharField(max_length=100, blank=True)
    remediation_status = models.CharField(max_length=20, default='new', choices=[(value, value.title())
        for value in ('new', 'triaged', 'planned', 'verifying', 'closed', 'risk_accepted')])
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='siem_vulnerability_assignments')
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'provider', 'source_id'],
            condition=~models.Q(source_id=''), name='siem_vulnerability_source')]
        ordering = ['severity', '-created_at']


class VulnerabilityNote(TenantRecord):
    finding = models.ForeignKey(VulnerabilityFinding, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ['created_at', 'id']

class WazuhConnection(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.CASCADE, related_name="siem_wazuh_connections")
    source_namespace = models.UUIDField(default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80, default="Default")
    deployment_type = models.CharField(max_length=20, choices=[
        ("ssh_tunnel", "Local SSH tunnel"),
        ("same_host", "Same-host Docker"),
        ("custom", "Custom"),
    ], default="custom")
    is_active = models.BooleanField(default=True)
    manager_url = models.URLField(max_length=500)
    indexer_url = models.URLField(max_length=500)
    manager_tls_server_name = models.CharField(max_length=253, blank=True, default="")
    indexer_tls_server_name = models.CharField(max_length=253, blank=True, default="")
    manager_user = models.CharField(max_length=150)
    indexer_user = models.CharField(max_length=150)
    manager_password_encrypted = models.TextField(blank=True, editable=False)
    indexer_password_encrypted = models.TextField(blank=True, editable=False)
    index_pattern = models.CharField(max_length=150, default="wazuh-alerts-4.x-*")
    ca_certificate = models.TextField(blank=True)
    dedicated = models.BooleanField(default=False)
    enabled = models.BooleanField(default=False)
    last_test_at = models.DateTimeField(null=True, blank=True)
    last_test_status = models.CharField(max_length=12, default="never")
    last_test_message = models.CharField(max_length=500, blank=True)
    inventory_synced_at = models.DateTimeField(null=True, blank=True)
    inventory_counts = models.JSONField(default=dict, blank=True)
    vulnerabilities_enabled = models.BooleanField(default=False)
    sca_enabled = models.BooleanField(default=False)
    vulnerability_index_pattern = models.CharField(max_length=150, default='wazuh-states-vulnerabilities-*')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'security source connection'
        permissions = [("configure_wazuh", "Can configure and test this organization's security source connection"),
            ("sync_wazuh", "Can import this organization's security endpoint alerts")]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="siem_wazuh_profile_name"),
            models.UniqueConstraint(fields=["tenant"], condition=models.Q(is_active=True), name="siem_one_active_wazuh_profile"),
        ]


class WazuhManagementProfile(models.Model):
    """Separate, disabled-by-default write identity for the active dedicated source."""
    connection = models.OneToOneField(WazuhConnection, primary_key=True, on_delete=models.CASCADE,
        related_name='management_profile')
    username = models.CharField(max_length=150, blank=True)
    password_encrypted = models.TextField(blank=True, editable=False)
    enabled = models.BooleanField(default=False)
    enrollment_enabled = models.BooleanField(default=False)
    group_prefix = models.CharField(max_length=60, default='erp-')
    agent_prefix = models.CharField(max_length=60, default='erp-')
    route_sha256 = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'agent management profile'
        permissions = [
            ('configure_wazuh_management', 'Can configure the separate agent management identity'),
            ('create_wazuh_group', 'Can create endpoint groups in the configured ERP prefix'),
            ('assign_wazuh_group', 'Can add an endpoint to a managed group'),
            ('enroll_wazuh_agent', 'Can register agents and collect their enrollment key once'),
        ]


class WazuhManagementOperation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(WazuhConnection, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=20, choices=[(v, v.replace('_', ' ').title())
        for v in ('create_group', 'assign_group', 'enroll_agent')])
    request_sha256 = models.CharField(max_length=64)
    target = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='running', choices=[(v, v.title())
        for v in ('running', 'applied', 'rejected', 'unknown')])
    message = models.CharField(max_length=500, blank=True)
    agent_id = models.CharField(max_length=80, blank=True)
    key_encrypted = models.TextField(blank=True, editable=False)
    key_expires_at = models.DateTimeField(null=True)
    key_collected_at = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = 'agent management request'
        ordering = ['-created_at', 'id']
        indexes = [models.Index(fields=['connection', 'status', 'lease_until'], name='siem_management_busy')]


class WazuhImportState(models.Model):
    connection = models.OneToOneField(WazuhConnection, primary_key=True, on_delete=models.CASCADE, related_name='import_state')
    run_token = models.UUIDField(null=True, editable=False)
    lease_until = models.DateTimeField(null=True)
    status = models.CharField(max_length=12, default='never')
    cancel_requested_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    window_start = models.DateTimeField(null=True)
    window_end = models.DateTimeField(null=True)
    counts = models.JSONField(default=dict)
    message = models.CharField(max_length=500, blank=True)


class WazuhImportCheckpoint(models.Model):
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.CASCADE, related_name="siem_wazuh_checkpoints")
    source_namespace = models.UUIDField()
    last_successful_end = models.DateTimeField(null=True, blank=True)
    run_token = models.UUIDField(null=True, editable=False)
    lease_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "source_namespace"], name="siem_wazuh_checkpoint_source"),
        ]


class WazuhSyncSchedule(models.Model):
    """Organization opt-in; follows its active connection and source checkpoint."""
    tenant = models.OneToOneField("Platform_Core.Tenant", primary_key=True, on_delete=models.CASCADE)
    enabled = models.BooleanField(default=False)
    poll_seconds = models.PositiveSmallIntegerField(default=15)
    inventory_seconds = models.PositiveSmallIntegerField(default=300)
    maximum = models.PositiveSmallIntegerField(default=2000)
    window_seconds = models.PositiveSmallIntegerField(default=30)
    initial_start_at = models.DateTimeField(default=timezone.now)
    next_alert_at = models.DateTimeField(default=timezone.now)
    next_inventory_at = models.DateTimeField(default=timezone.now)
    next_vulnerability_at = models.DateTimeField(default=timezone.now)
    next_sca_at = models.DateTimeField(default=timezone.now)
    last_success_at = models.DateTimeField(null=True, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=20, default="waiting")
    message = models.CharField(max_length=500, blank=True)


class WazuhWorkerLease(models.Model):
    """One worker across this ERP database, independent of open browser tabs."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    run_token = models.UUIDField(null=True, editable=False)
    lease_until = models.DateTimeField(null=True)
    heartbeat_at = models.DateTimeField(null=True)


class WazuhVulnerabilityState(models.Model):
    endpoint = models.OneToOneField(Endpoint, primary_key=True, on_delete=models.CASCADE, related_name='vulnerability_sync')
    source_namespace = models.UUIDField(null=True, blank=True)
    index_pattern = models.CharField(max_length=150, blank=True)
    run_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    status = models.CharField(max_length=20, default='never')
    synced_at = models.DateTimeField(null=True)
    last_attempt_at = models.DateTimeField(default=timezone.now)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    counts = models.JSONField(default=dict)
    message = models.CharField(max_length=500, blank=True)


class SecurityReport(TenantRecord):
    name = models.CharField(max_length=160)
    template = models.CharField(max_length=30)
    period_days = models.PositiveSmallIntegerField(default=7)
    filters = models.JSONField(default=dict)
    shared = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='siem_report_definitions')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name', 'id']
        permissions = [
            ('export_securityreport', 'Can download security reports as PDF, Excel or CSV'),
            ('share_securityreport', 'Can share security reports with authorized organization roles'),
        ]


class SecurityReportSchedule(TenantRecord):
    report = models.ForeignKey(SecurityReport, on_delete=models.CASCADE, related_name='schedules')
    membership = models.ForeignKey('Platform_Core.OrganizationMembership', null=True, on_delete=models.SET_NULL)
    cadence = models.CharField(max_length=10, default='weekly')
    timezone_name = models.CharField(max_length=80, default='Africa/Nairobi')
    hour = models.PositiveSmallIntegerField(default=8)
    weekday = models.PositiveSmallIntegerField(default=0)
    monthday = models.PositiveSmallIntegerField(default=1)
    enabled = models.BooleanField(default=True)
    next_run_at = models.DateTimeField()
    last_run_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=20, default='waiting')
    message = models.CharField(max_length=500, blank=True)
    run_token = models.UUIDField(null=True, editable=False)
    lease_until = models.DateTimeField(null=True)

    class Meta:
        ordering = ['next_run_at', 'id']


class SecurityReportRun(TenantRecord):
    report = models.ForeignKey(SecurityReport, null=True, on_delete=models.SET_NULL, related_name='runs')
    schedule = models.ForeignKey(SecurityReportSchedule, null=True, on_delete=models.SET_NULL, related_name='runs')
    scheduled_for = models.DateTimeField(null=True)
    title = models.CharField(max_length=160)
    template = models.CharField(max_length=30)
    shared = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='siem_report_runs')
    status = models.CharField(max_length=12, default='running')
    finished_at = models.DateTimeField(null=True)
    payload = models.JSONField(default=dict)
    digest = models.CharField(max_length=64, blank=True)
    message = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['schedule', 'scheduled_for'],
            condition=models.Q(schedule__isnull=False), name='siem_report_schedule_slot')]


class SecurityReportReview(TenantRecord):
    run = models.ForeignKey(SecurityReportRun, on_delete=models.CASCADE, related_name='reviews')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    decision = models.CharField(max_length=20, choices=[('reviewed', 'Reviewed'), ('changes_requested', 'Changes requested')])
    note = models.TextField()

    class Meta:
        ordering = ['created_at', 'id']


class SecurityControl(TenantRecord):
    code = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    framework = models.CharField(max_length=100, default='Organization security baseline')
    status = models.CharField(max_length=20, default='not_assessed', choices=[(value, value.replace('_', ' ').title())
        for value in ('not_assessed', 'in_progress', 'effective', 'gap', 'not_applicable')])
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    review_due = models.DateField(null=True, blank=True)
    evidence = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['framework', 'code']
        constraints = [models.UniqueConstraint(fields=['tenant', 'is_synthetic', 'code'], name='siem_control_code_source')]


class SecurityControlNote(TenantRecord):
    control = models.ForeignKey(SecurityControl, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)

    class Meta:
        ordering = ['created_at', 'id']


class ScaPolicy(TenantRecord):
    endpoint = models.ForeignKey(Endpoint, on_delete=models.CASCADE, related_name='sca_policies')
    source_namespace = models.UUIDField()
    policy_id = models.CharField(max_length=160)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    passed = models.PositiveIntegerField()
    failed = models.PositiveIntegerField()
    invalid = models.PositiveIntegerField()
    total_checks = models.PositiveIntegerField()
    score = models.FloatField(null=True)
    start_scan = models.DateTimeField(null=True)
    end_scan = models.DateTimeField(null=True)
    hash_file = models.CharField(max_length=128)
    references = models.TextField(blank=True)
    synced_at = models.DateTimeField()

    class Meta:
        ordering = ['endpoint__hostname', 'name']
        constraints = [models.UniqueConstraint(fields=['endpoint', 'source_namespace', 'policy_id'], name='siem_sca_policy_source')]


class ScaCheck(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    policy = models.ForeignKey(ScaPolicy, on_delete=models.CASCADE, related_name='checks')
    check_id = models.CharField(max_length=80)
    title = models.CharField(max_length=500)
    result = models.CharField(max_length=30)
    description = models.TextField(blank=True)
    rationale = models.TextField(blank=True)
    remediation = models.TextField(blank=True)
    reason = models.TextField(blank=True)
    references = models.TextField(blank=True)
    compliance = models.JSONField(default=list)

    class Meta:
        ordering = ['check_id']
        constraints = [models.UniqueConstraint(fields=['policy', 'check_id'], name='siem_sca_check_identity')]


class ScaSyncState(models.Model):
    endpoint = models.OneToOneField(Endpoint, primary_key=True, on_delete=models.CASCADE, related_name='sca_sync')
    source_namespace = models.UUIDField(null=True)
    synced_at = models.DateTimeField(null=True)
    last_attempt_at = models.DateTimeField(null=True)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    run_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    status = models.CharField(max_length=20, default='never')
    message = models.CharField(max_length=500, blank=True)
    counts = models.JSONField(default=dict)


class ThreatIndicator(TenantRecord):
    kind = models.CharField(max_length=20, choices=[('ip', 'IP address'), ('sha256', 'SHA256')])
    value = models.CharField(max_length=255)
    title = models.CharField(max_length=200)
    provenance = models.CharField(max_length=255)
    confidence = models.CharField(max_length=12, choices=[('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='low')
    expires_at = models.DateTimeField(null=True, blank=True)
    enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'id']
        constraints = [models.UniqueConstraint(fields=['tenant', 'is_synthetic', 'kind', 'value'], name='siem_indicator_identity')]
        permissions = [('correlate_threatindicator', 'Can correlate indicators with stored endpoint observations')]


class ThreatMatch(TenantRecord):
    indicator = models.ForeignKey(ThreatIndicator, on_delete=models.PROTECT, related_name='matches')
    event = models.ForeignKey(SecurityEvent, on_delete=models.CASCADE, related_name='indicator_matches')
    matched_field = models.CharField(max_length=80)
    # Preserve the supplied provenance/confidence at the time of the match.
    indicator_snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='new', choices=[(v, v.replace('_', ' ').title()) for v in ('new', 'triaged', 'false_positive', 'escalated')])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'id']
        constraints = [models.UniqueConstraint(fields=['indicator', 'event'], name='siem_indicator_event')]


class ThreatMatchNote(TenantRecord):
    match = models.ForeignKey(ThreatMatch, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)

    class Meta:
        ordering = ['created_at', 'id']


class BehaviorFinding(TenantRecord):
    endpoint = models.ForeignKey(Endpoint, on_delete=models.PROTECT, related_name='behavior_findings')
    principal = models.CharField(max_length=120)
    kind = models.CharField(max_length=40)
    window_start = models.DateTimeField()
    window_end = models.DateTimeField()
    title = models.CharField(max_length=255)
    explanation = models.TextField()
    evidence = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='new', choices=[(v, v.replace('_', ' ').title()) for v in ('new', 'triaged', 'benign', 'escalated')])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'id']
        constraints = [models.UniqueConstraint(fields=['tenant', 'is_synthetic', 'endpoint', 'principal', 'kind', 'window_start'], name='siem_behavior_window')]
        permissions = [('run_behavioranalysis', 'Can run explainable local behavior comparisons')]


class BehaviorNote(TenantRecord):
    finding = models.ForeignKey(BehaviorFinding, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)

    class Meta:
        ordering = ['created_at', 'id']


class ResponsePlan(TenantRecord):
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name='response_plans')
    template = models.CharField(max_length=40)
    template_version = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=255)
    status = models.CharField(max_length=20, default='draft', choices=[(v, v.title()) for v in ('draft', 'approved', 'running', 'completed', 'cancelled')])
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='siem_created_response_plans')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='siem_approved_response_plans')
    approved_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'id']
        permissions = [('approve_responseplan', 'Can approve response playbooks created by another organization member')]


class ResponseTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    plan = models.ForeignKey(ResponsePlan, on_delete=models.CASCADE, related_name='tasks')
    position = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=255)
    guidance = models.TextField()
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default='pending')
    completion_evidence = models.TextField(blank=True)
    completed_at = models.DateTimeField(null=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='siem_completed_response_tasks')

    class Meta:
        ordering = ['position', 'id']
        constraints = [models.UniqueConstraint(fields=['plan', 'position'], name='siem_response_step')]


class ResponseApproval(models.Model):
    """Immutable submission snapshot bridging SIEM UUIDs to the ERP inbox IDs."""
    id = models.AutoField(primary_key=True)
    plan = models.ForeignKey(ResponsePlan, on_delete=models.PROTECT, related_name='approval_requests')
    inbox_item = models.OneToOneField('Platform_Core.WorkflowInboxItem', null=True, on_delete=models.PROTECT,
        related_name='siem_response_request')
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='siem_submitted_response_approvals')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='siem_response_approvals')
    status = models.CharField(max_length=20, default='pending', choices=[(v, v.title())
        for v in ('pending', 'approved', 'rejected', 'withdrawn')])
    snapshot = models.JSONField(default=dict)
    snapshot_sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['plan'], condition=models.Q(status='pending'),
            name='siem_one_pending_response')]


class ResponseNote(TenantRecord):
    plan = models.ForeignKey(ResponsePlan, on_delete=models.CASCADE, related_name='notes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    text = models.TextField()
    action = models.CharField(max_length=40)

    class Meta:
        ordering = ['created_at', 'id']


class TrainingAttempt(TenantRecord):
    participant = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    scenario = models.CharField(max_length=40)
    version = models.PositiveSmallIntegerField(default=1)
    answers = models.JSONField(default=dict)
    earned = models.PositiveSmallIntegerField()
    possible = models.PositiveSmallIntegerField()
    passed = models.BooleanField()
    feedback = models.JSONField(default=list)

    class Meta:
        ordering = ['-created_at', 'id']
        permissions = [('view_all_trainingattempt', 'Can review all organization training assessments')]


class SecurityNotificationPreference(models.Model):
    tenant = models.ForeignKey('Platform_Core.Tenant', on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    is_synthetic = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    minimum_severity = models.CharField(max_length=20, default='high')
    last_reviewed_at = models.DateTimeField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'user', 'is_synthetic'], name='siem_notification_owner')]
