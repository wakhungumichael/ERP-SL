"""Logical documents, immutable file versions and configurable records metadata."""
import uuid

from django.conf import settings
from django.db import models
from .storage import private_storage


def private_upload(instance, filename):
    # Never publish a repository file URL. The authenticated download API owns access.
    return f"records_private/{instance.document.tenant_id}/{uuid.uuid4().hex}"


class TenantRecord(models.Model):
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class RetentionSchedule(TenantRecord):
    name = models.CharField(max_length=180)
    retention_days = models.PositiveIntegerField(default=365)
    trigger = models.CharField(max_length=20, choices=[("declaration", "Record declaration"), ("registration", "Registration")], default="declaration")
    final_action = models.CharField(max_length=20, choices=[("archive", "Archive"), ("dispose", "Controlled disposition")], default="archive")
    description = models.TextField(blank=True)

    class Meta:
        unique_together = [("tenant", "name")]


class DataClass(TenantRecord):
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=180)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    retention_schedule = models.ForeignKey(RetentionSchedule, on_delete=models.PROTECT, null=True, blank=True)
    description = models.TextField(blank=True)
    standard_requirements = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("tenant", "code")]


class Descriptor(TenantRecord):
    TYPE_CHOICES = [(v, v.title()) for v in ("text", "number", "date", "currency", "boolean", "lookup")]
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=180)
    field_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default="text")
    is_global = models.BooleanField(default=False)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    # lookup options: {value, label, parent_value?}; parent controls linked dropdowns.
    options = models.JSONField(default=list, blank=True)
    validation = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("tenant", "code")]


class MetadataField(TenantRecord):
    """Reusable descriptor binding; children can override inherited requirements."""
    data_class = models.ForeignKey(DataClass, on_delete=models.CASCADE, related_name="fields")
    descriptor = models.ForeignKey(Descriptor, on_delete=models.PROTECT)
    required = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)
    # {descriptor_code: expected_value}, all comparisons must match.
    condition = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = [("data_class", "descriptor")]
        ordering = ["position", "id"]


class Classification(TenantRecord):
    code = models.CharField(max_length=80)
    name = models.CharField(max_length=180)
    level = models.CharField(max_length=30, choices=[(v, v.title()) for v in (
        "organization", "department", "function", "activity", "category", "type", "subcategory", "project")])
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    additional_parents = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="shared_children")
    data_class = models.ForeignKey(DataClass, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        unique_together = [("tenant", "code")]


class NumberingSequence(TenantRecord):
    name = models.CharField(max_length=180)
    prefix = models.CharField(max_length=30, default="DOC")
    department = models.CharField(max_length=180, blank=True)
    document_type = models.CharField(max_length=100, blank=True)
    direction = models.CharField(max_length=20, blank=True, choices=[("", "Any"), ("incoming", "Incoming"), ("outgoing", "Outgoing"), ("internal", "Internal")])
    year = models.PositiveIntegerField(default=0)
    next_number = models.PositiveIntegerField(default=1)
    padding = models.PositiveSmallIntegerField(default=5)

    class Meta:
        unique_together = [("tenant", "name")]


class Document(TenantRecord):
    capture_settings = models.JSONField(default=dict, blank=True)
    reference = models.CharField(max_length=100)
    title = models.CharField(max_length=255)
    document_type = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=180, blank=True)
    business_function = models.CharField(max_length=180, blank=True)
    subject = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    originator = models.CharField(max_length=180, blank=True)
    sender = models.CharField(max_length=255, blank=True)
    recipient = models.CharField(max_length=255, blank=True)
    document_date = models.DateField(null=True, blank=True)
    received_date = models.DateField(null=True, blank=True)
    review_date = models.DateField(null=True, blank=True)
    registered_at = models.DateTimeField(null=True, blank=True)
    declared_at = models.DateTimeField(null=True, blank=True)
    retention_due = models.DateField(null=True, blank=True)
    confidentiality = models.CharField(max_length=20, default="internal", choices=[("internal", "Internal"), ("confidential", "Confidential"), ("restricted", "Restricted")])
    role_restricted = models.BooleanField(default=False)
    record_status = models.CharField(max_length=30, default="draft", choices=[(v, v.replace("_", " ").title()) for v in (
        "draft", "registered", "record", "archived", "disposition_pending", "disposed")])
    workflow_status = models.CharField(max_length=30, default="draft")
    workflow_stage = models.CharField(max_length=180, blank=True)
    branch = models.ForeignKey("Platform_Core.TenantBranch", on_delete=models.PROTECT, null=True, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_records")
    custodian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="custodied_records", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="captured_records")
    data_class = models.ForeignKey(DataClass, on_delete=models.PROTECT, null=True, blank=True)
    classification = models.ForeignKey(Classification, on_delete=models.PROTECT, null=True, blank=True)
    retention_schedule = models.ForeignKey(RetentionSchedule, on_delete=models.PROTECT, null=True, blank=True)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    related_documents = models.ManyToManyField("self", blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    keywords = models.JSONField(default=list, blank=True)
    current_version = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=1)
    checked_out_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="checked_out_records")
    checked_out_at = models.DateTimeField(null=True, blank=True)
    # Project-only documents require project/task scope even when marked internal.
    project_access_only = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        unique_together = [("tenant", "reference")]
        permissions = [
            ("manage_record_configuration", "Can configure metadata and file plans"),
            ("register_document", "Can register documents"),
            ("declare_document", "Can declare official records"),
            ("manage_document_access", "Can grant document access"),
            ("view_classified_document", "Can view role-restricted classified documents"),
            ("manage_legal_hold", "Can manage records legal holds"),
            ("dispose_document", "Can approve controlled disposition"),
        ]
        indexes = [models.Index(fields=["tenant", "department", "record_status"]),
                   models.Index(fields=["tenant", "-created_at", "-id"], name="records_tenant_browse_idx"),
                   models.Index(fields=["tenant", "record_status", "-created_at", "-id"], name="records_status_browse_idx")]


class CaptureProfile(TenantRecord):
    branch = models.ForeignKey("Platform_Core.TenantBranch", on_delete=models.PROTECT, null=True, blank=True)
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    folder_alias = models.SlugField(max_length=80, blank=True)
    data_class = models.ForeignKey(DataClass, on_delete=models.PROTECT, null=True, blank=True)
    classification = models.ForeignKey(Classification, on_delete=models.PROTECT, null=True, blank=True)
    department = models.CharField(max_length=180, blank=True)
    confidentiality = models.CharField(max_length=20, choices=[(v, v.title()) for v in ("internal", "confidential", "restricted")], default="internal")
    direction = models.CharField(max_length=20, blank=True, choices=[("", "None"), ("incoming", "Incoming"), ("outgoing", "Outgoing"), ("internal", "Internal")])
    ocr_enabled = models.BooleanField(default=True)
    ocr_language = models.CharField(max_length=80, default="eng")
    max_pages = models.PositiveSmallIntegerField(default=50)

    class Meta:
        unique_together = [("tenant", "code")]


class ScanReceipt(TenantRecord):
    profile = models.ForeignKey(CaptureProfile, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    original_name = models.CharField(max_length=255)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)

    class Meta:
        unique_together = [("profile", "sha256")]


class DocumentVersion(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    file = models.FileField(upload_to=private_upload, storage=private_storage, max_length=500)
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64, db_index=True)
    description = models.TextField(blank=True)
    change_reason = models.TextField()
    is_signed = models.BooleanField(default=False)
    approval_status = models.CharField(max_length=20, default="draft")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    extracted_text = models.TextField(blank=True)
    extraction_status = models.CharField(max_length=20, default="pending")
    inspection = models.JSONField(default=dict, blank=True)
    capture_settings = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-number"]
        unique_together = [("document", "number")]
        indexes = [models.Index(fields=["extraction_status", "id"], name="records_extract_queue_idx")]


class DocumentEvent(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    reason = models.TextField(blank=True)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["document", "-created_at", "-id"], name="records_event_history_idx")]


class DocumentAccess(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="access_grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    can_edit = models.BooleanField(default=False)

    class Meta:
        unique_together = [("document", "user")]


class LegalHold(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="legal_holds")
    reason = models.TextField()
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="placed_record_holds")
    placed_at = models.DateTimeField(auto_now_add=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="released_record_holds", null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)


class DocumentLink(models.Model):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="links")
    if "SL_Projects" in settings.SL_PRODUCT_APPS:
        project = models.ForeignKey("SL_Projects.Project", on_delete=models.PROTECT, null=True, blank=True)
        task = models.ForeignKey("SL_Projects.ProjectTask", on_delete=models.PROTECT, null=True, blank=True)
        milestone = models.ForeignKey("SL_Projects.ProjectMilestone", on_delete=models.PROTECT, null=True, blank=True)
    else:
        project_id = models.PositiveBigIntegerField(null=True, blank=True)
        task_id = models.PositiveBigIntegerField(null=True, blank=True)
        milestone_id = models.PositiveBigIntegerField(null=True, blank=True)
    if "SL_Ticketing" in settings.SL_PRODUCT_APPS:
        issue = models.ForeignKey("SL_Ticketing.Ticket", on_delete=models.PROTECT, null=True, blank=True)
    else:
        issue_id = models.PositiveBigIntegerField(null=True, blank=True)
    purpose = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RegistryEntry(models.Model):
    document = models.OneToOneField(Document, on_delete=models.PROTECT, related_name="registry")
    direction = models.CharField(max_length=20, choices=[(v, v.title()) for v in ("incoming", "outgoing", "internal")])
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    assigned_department = models.CharField(max_length=180, blank=True)
    due_date = models.DateField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    response_document = models.ForeignKey(Document, on_delete=models.PROTECT, null=True, blank=True, related_name="correspondence_responses")
    dispatch_method = models.CharField(max_length=80, blank=True)
    dispatch_reference = models.CharField(max_length=180, blank=True)


class SavedSearch(TenantRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=180)
    filters = models.JSONField(default=dict)

    class Meta:
        unique_together = [("tenant", "user", "name")]


class DocumentSearchIndex(models.Model):
    document = models.OneToOneField(Document, on_delete=models.CASCADE, related_name="search_index", primary_key=True)
    text = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=0)
    indexed_at = models.DateTimeField(auto_now=True)


class ScannerStation(TenantRecord):
    name = models.CharField(max_length=180)
    connection_type = models.CharField(max_length=16, blank=True)
    adapter = models.CharField(max_length=16, blank=True)
    device = models.CharField(max_length=500, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True)


class ScanJob(TenantRecord):
    station = models.ForeignKey(ScannerStation, on_delete=models.PROTECT)
    profile = models.ForeignKey(CaptureProfile, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    pages = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=20, default="queued")
    claimed_at = models.DateTimeField(null=True, blank=True)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, null=True, blank=True)
    error = models.CharField(max_length=250, blank=True)
    request_role = models.CharField(max_length=250, blank=True)
    profile_revision = models.DateTimeField(null=True, blank=True)


class IntegrationClient(TenantRecord):
    name = models.CharField(max_length=180)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    token_hash = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField(default=list)
    role_name = models.CharField(max_length=250, blank=True)
    is_active = models.BooleanField(default=True)


class ExchangeReceipt(models.Model):
    client = models.ForeignKey(IntegrationClient, on_delete=models.PROTECT)
    key = models.CharField(max_length=180)
    fingerprint = models.CharField(max_length=64)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)

    class Meta:
        unique_together = [("client", "key")]


class OfficeEditingPolicy(TenantRecord):
    auto_track_changes = models.BooleanField(default=True)

    class Meta:
        unique_together = [("tenant",)]


class MicrosoftConnection(TenantRecord):
    # Credentials are supplied by the operator; no secrets in organization forms.
    directory_id = models.UUIDField()
    client_id = models.UUIDField()
    outlook_enabled = models.BooleanField(default=False)
    office_enabled = models.BooleanField(default=False)

    class Meta:
        unique_together = [("tenant",)]


class MicrosoftIdentity(models.Model):
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    encrypted_cache = models.TextField(blank=True)
    encrypted_flow = models.TextField(blank=True)
    flow_created_at = models.DateTimeField(null=True, blank=True)
    config_fingerprint = models.CharField(max_length=64, blank=True)
    flow_state_hash = models.CharField(max_length=64, null=True, blank=True, unique=True)

    class Meta:
        unique_together = [("tenant", "user")]


class MailImport(models.Model):
    identity = models.ForeignKey(MicrosoftIdentity, on_delete=models.PROTECT)
    source_hash = models.CharField(max_length=64)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)

    class Meta:
        unique_together = [("identity", "source_hash")]


class OfficeEditSession(TenantRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    revision = models.PositiveIntegerField()
    checkout_at = models.DateTimeField()
    item_id = models.CharField(max_length=500, blank=True)
    web_url = models.URLField(max_length=2000, blank=True)
    working_copy_sha256 = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=30, default="preparing")


class CollaborativeOfficeSession(TenantRecord):
    """One shared, version-bound working session for a document."""
    key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="collaborative_sessions")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_collaborative_sessions")
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="collaborative_sessions")
    version = models.PositiveIntegerField()
    revision = models.PositiveIntegerField()
    checkout_at = models.DateTimeField()
    status = models.CharField(max_length=24, default="active")
    committed_version = models.PositiveIntegerField(null=True, blank=True)


class DocumentIdentity(models.Model):
    """Stable document identifier for API contracts independent of local PKs."""
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    document = models.OneToOneField(Document, on_delete=models.PROTECT, related_name="exchange_identity")


class ExternalDocumentReference(models.Model):
    """Untrusted foreign identifiers; they never confer local document access."""
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="external_references")
    source_instance = models.UUIDField()
    source_module = models.SlugField(max_length=80)
    entity_type = models.SlugField(max_length=80)
    entity_id = models.CharField(max_length=180)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "source_instance", "source_module", "entity_type", "entity_id"], name="records_external_reference_unique")]
