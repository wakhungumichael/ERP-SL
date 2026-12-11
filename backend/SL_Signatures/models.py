"""Signing product records. ERP source references never control the signing engine."""
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.utils import timezone


def private_storage():
    alias = getattr(settings, "SIGNING_STORAGE_ALIAS", "")
    if alias:
        from django.core.files.storage import storages
        return storages[alias]
    return FileSystemStorage(location=getattr(settings, "SIGNING_STORAGE_ROOT",
        Path(settings.MEDIA_ROOT).parent / "private_records"))


def document_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".docx", ".png", ".zip"}:
        suffix = ".bin"
    return f"signing-engine/{instance.tenant_id}/{uuid.uuid4().hex}{suffix}"


class Scoped(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("Platform_Core.TenantBranch", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True


class Provider(models.Model):
    code = models.SlugField(primary_key=True, max_length=80)
    name = models.CharField(max_length=200)
    country = models.CharField(max_length=2, default="KE")
    website = models.URLField(blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=80, blank=True)
    category = models.CharField(max_length=30, choices=[(x, x) for x in
        ["certification", "signing", "identity", "timestamp"]], default="certification")
    accreditation = models.CharField(max_length=30, choices=[(x, x) for x in
        ["accredited", "licensed_not_accredited", "unverified", "expired", "suspended"]], default="unverified")
    accreditation_reference = models.CharField(max_length=100, blank=True)
    verification_source = models.URLField(blank=True)
    verified_on = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]


class ProviderCapability(models.Model):
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="capabilities")
    operation = models.CharField(max_length=60)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "operation"], name="signing_provider_operation")]


class ProviderConfig(Scoped):
    provider = models.ForeignKey(Provider, on_delete=models.PROTECT, related_name="configurations")
    adapter = models.CharField(max_length=80, blank=True)
    environment = models.CharField(max_length=12, choices=[("sandbox", "Sandbox"), ("production", "Production")], default="sandbox")
    api_base_url = models.URLField(blank=True)
    auth_method = models.CharField(max_length=30, blank=True)
    client_id = models.CharField(max_length=200, blank=True)
    profile_key = models.CharField(max_length=80, blank=True)
    active = models.BooleanField(default=False)
    priority = models.PositiveIntegerField(default=100)
    transaction_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    currency = models.CharField(max_length=3, default="KES")
    sender_id = models.CharField(max_length=80, blank=True)
    message_format = models.CharField(max_length=10, choices=[("json", "JSON"), ("form", "Form")], default="json")
    recipient_field = models.CharField(max_length=80, default="to")
    message_field = models.CharField(max_length=80, default="message")
    sender_field = models.CharField(max_length=80, default="from")
    static_payload = models.JSONField(default=dict, blank=True)
    idempotency_header = models.CharField(max_length=80, blank=True)
    supports_idempotency = models.BooleanField(default=False)
    response_id_field = models.CharField(max_length=80, blank=True)


class ProviderCredential(models.Model):
    configuration = models.OneToOneField(ProviderConfig, on_delete=models.CASCADE, related_name="credential")
    ciphertext = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)


METHODS = [(x, x.replace("_", " ").title()) for x in ["click_to_sign", "drawn_signature", "uploaded_signature", "email_verification", "otp_verification", "certificate_based"]]


class SigningPolicy(Scoped):
    enabled = models.BooleanField(default=False)
    allow_external = models.BooleanField(default=False)
    require_otp = models.BooleanField(default=False)
    allow_delegation = models.BooleanField(default=False)
    reminder_days = models.PositiveIntegerField(default=3)
    permitted_methods = models.JSONField(default=list, blank=True)
    default_expiry_days = models.PositiveIntegerField(default=14)
    retention_days = models.PositiveIntegerField(default=2555)
    max_document_bytes = models.PositiveIntegerField(default=20971520)
    approved_providers = models.ManyToManyField(Provider, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], condition=models.Q(branch__isnull=True), name="signing_tenant_policy"),
            models.UniqueConstraint(fields=["tenant", "branch"], condition=models.Q(branch__isnull=False), name="signing_branch_policy"),
        ]


class SignatureProfile(Scoped):
    name = models.CharField(max_length=120)
    method = models.CharField(max_length=30, choices=METHODS)
    minimum_assurance = models.CharField(max_length=30, choices=[("electronic_acceptance", "Electronic acceptance"), ("certificate_based", "Certificate based")])
    provider_config = models.ForeignKey(ProviderConfig, on_delete=models.PROTECT, null=True, blank=True)
    document_category = models.CharField(max_length=80, blank=True)
    active = models.BooleanField(default=True)


class Document(Scoped):
    title = models.CharField(max_length=255)
    reference = models.CharField(max_length=120, blank=True)
    category = models.CharField(max_length=80, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_module = models.CharField(max_length=80, blank=True)
    source_record_type = models.CharField(max_length=80, blank=True)
    source_record_id = models.CharField(max_length=120, blank=True)
    source_document_id = models.CharField(max_length=120, blank=True)


class DocumentVersion(Scoped):
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    file = models.FileField(storage=private_storage, upload_to=document_path, max_length=500)
    sha256 = models.CharField(max_length=64)
    byte_size = models.PositiveIntegerField()
    page_count = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "number"], name="signing_document_version")]


STATES = ["draft", "submitted", "pending_signature", "partially_signed", "completed", "rejected", "declined", "expired", "cancelled", "failed", "voided"]


class SigningRequest(Scoped):
    document_version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, related_name="requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    profile = models.ForeignKey(SignatureProfile, on_delete=models.PROTECT, null=True, blank=True)
    provider_config = models.ForeignKey(ProviderConfig, on_delete=models.PROTECT, null=True, blank=True)
    external_reference = models.CharField(max_length=120, blank=True)
    idempotency_key = models.CharField(max_length=120, null=True, blank=True)
    payload_sha256 = models.CharField(max_length=64, blank=True)
    method = models.CharField(max_length=30, choices=METHODS, default="click_to_sign")
    assurance = models.CharField(max_length=30, default="electronic_acceptance")
    mode = models.CharField(max_length=20, choices=[("sequential", "Sequential"), ("parallel", "Parallel")], default="sequential")
    status = models.CharField(max_length=25, choices=[(x, x) for x in STATES], default="draft")
    expires_at = models.DateTimeField()
    due_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    output_file = models.FileField(storage=private_storage, upload_to=document_path, max_length=500, blank=True)
    output_sha256 = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=1000, blank=True)
    last_reminded_at = models.DateTimeField(null=True, blank=True)
    workflow = models.ForeignKey("Workflow", on_delete=models.PROTECT, null=True, blank=True)
    signing_error = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["tenant", "idempotency_key"], condition=models.Q(idempotency_key__isnull=False), name="signing_request_idempotency")]
        permissions = [(f"signature_{name}", label) for name, label in [
            ("view", "View signing records"), ("create", "Create signing requests"),
            ("submit", "Submit signing requests"), ("approve", "Approve signing documents"),
            ("sign", "Sign assigned documents"), ("cancel", "Cancel signing requests"),
            ("verify", "Verify signing evidence"), ("download", "Download signing documents"),
            ("manage_workflows", "Manage signing workflows"), ("manage_providers", "Manage signing providers"),
            ("manage_settings", "Manage signing settings"), ("view_audit", "View signing evidence"),
            ("manage_subscriptions", "Manage signing subscriptions")]]


class Signatory(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="signatories")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=200)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    organization = models.CharField(max_length=200, blank=True)
    designation = models.CharField(max_length=120, blank=True)
    role = models.CharField(max_length=80, blank=True)
    kind = models.CharField(max_length=20, choices=[("signer", "Signer"), ("approver", "Approver"), ("witness", "Witness")], default="signer")
    order = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, default="pending")
    token_hash = models.CharField(max_length=64, blank=True)
    acted_at = models.DateTimeField(null=True, blank=True)
    image = models.FileField(storage=private_storage, upload_to=document_path, max_length=500, blank=True)
    challenge_hash = models.CharField(max_length=64, blank=True)
    challenge_expires_at = models.DateTimeField(null=True, blank=True)
    challenge_attempts = models.PositiveIntegerField(default=0)
    proof_hash = models.CharField(max_length=64, blank=True)
    challenge_sent_at = models.DateTimeField(null=True, blank=True)
    signing_authorized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["order", "created_at", "id"]


FIELD_TYPES = ["signature", "initials", "full_name", "date_signed", "designation", "text", "checkbox", "approval", "witness", "seal"]


class SignatureField(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="fields")
    signatory = models.ForeignKey(Signatory, on_delete=models.PROTECT, related_name="fields")
    field_type = models.CharField(max_length=20, choices=[(x, x) for x in FIELD_TYPES])
    page = models.PositiveIntegerField(default=1)
    x = models.FloatField()
    y = models.FloatField()
    width = models.FloatField(default=0.25)
    height = models.FloatField(default=0.05)
    required = models.BooleanField(default=True)
    value = models.CharField(max_length=1000, blank=True)


class SigningEvent(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="events")
    sequence = models.PositiveIntegerField()
    event_type = models.CharField(max_length=80)
    actor = models.CharField(max_length=200, blank=True)
    payload = models.JSONField(default=dict)
    previous_hash = models.CharField(max_length=64, blank=True)
    digest = models.CharField(max_length=64)

    class Meta:
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["request", "sequence"], name="signing_event_sequence")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Signing evidence is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Signing evidence is append-only.")


class Verification(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="verifications")
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    result = models.CharField(max_length=40)
    details = models.JSONField(default=dict)


class Package(models.Model):
    code = models.SlugField(primary_key=True)
    name = models.CharField(max_length=100)
    currency = models.CharField(max_length=3, default="KES")
    monthly_fee = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    annual_fee = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    included_transactions = models.PositiveIntegerField(null=True, blank=True)
    included_documents = models.PositiveIntegerField(null=True, blank=True)
    internal_user_limit = models.PositiveIntegerField(null=True, blank=True)
    external_signatory_limit = models.PositiveIntegerField(null=True, blank=True)
    trial_days = models.PositiveIntegerField(default=14)
    allow_white_label = models.BooleanField(default=False)
    max_document_bytes = models.PositiveIntegerField(default=20971520)
    allow_api = models.BooleanField(default=False)
    allow_certificates = models.BooleanField(default=False)
    overage_charge = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    active = models.BooleanField(default=True)


class Subscription(Scoped):
    package = models.ForeignKey(Package, on_delete=models.PROTECT)
    source = models.CharField(max_length=12, choices=[("erp", "ERP"), ("standalone", "Standalone")])
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField()
    active = models.BooleanField(default=True)


class UsageRecord(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="usage")
    meter = models.CharField(max_length=40)
    action_key = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(default=1)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    currency = models.CharField(max_length=3, default="KES")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "meter", "action_key"], name="signing_usage_idempotency")]


class ApiClient(Scoped):
    name = models.CharField(max_length=100)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    key_hash = models.CharField(max_length=64, unique=True)
    key_prefix = models.CharField(max_length=16)
    scopes = models.JSONField(default=list)
    active = models.BooleanField(default=True)


class Webhook(Scoped):
    url = models.URLField()
    secret_ciphertext = models.TextField()
    active = models.BooleanField(default=True)


class WebhookDelivery(Scoped):
    webhook = models.ForeignKey(Webhook, on_delete=models.PROTECT)
    event = models.ForeignKey(SigningEvent, on_delete=models.PROTECT)
    attempts = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, default="pending")
    next_attempt_at = models.DateTimeField(default=timezone.now)
    response_code = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["webhook", "event"], name="signing_webhook_delivery")]


class Workflow(Scoped):
    name = models.CharField(max_length=120)
    mode = models.CharField(max_length=20, choices=[("sequential", "Sequential"), ("parallel", "Parallel")], default="sequential")
    active = models.BooleanField(default=True)


class WorkflowStep(models.Model):
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="steps")
    role = models.CharField(max_length=80)
    order = models.PositiveIntegerField(default=1)
    kind = models.CharField(max_length=20, choices=[("signer", "Signer"), ("approver", "Approver"), ("witness", "Witness")])
    category_condition = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["order", "id"]


class Certificate(Scoped):
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, related_name="certificates")
    signatory = models.ForeignKey(Signatory, on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    subject = models.CharField(max_length=1000)
    issuer = models.CharField(max_length=1000)
    serial_number = models.CharField(max_length=120)
    not_before = models.DateTimeField()
    not_after = models.DateTimeField()


class EvidencePackage(Scoped):
    request = models.OneToOneField(SigningRequest, on_delete=models.PROTECT, related_name="evidence_package")
    file = models.FileField(storage=private_storage, upload_to=document_path, max_length=500)
    sha256 = models.CharField(max_length=64)


class DocumentConversion(Scoped):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=255)
    source = models.FileField(storage=private_storage, upload_to=document_path, max_length=500)
    source_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=20, default="pending")
    version = models.ForeignKey(DocumentVersion, on_delete=models.PROTECT, null=True, blank=True)
    error = models.CharField(max_length=250, blank=True)


class AccountRegistration(Scoped):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    activated_at = models.DateTimeField(null=True, blank=True)


class NotificationPolicy(Scoped):
    email_enabled = models.BooleanField(default=True)
    sms_enabled = models.BooleanField(default=False)
    invite_by_email = models.BooleanField(default=True)
    invite_by_sms = models.BooleanField(default=False)
    otp_channel = models.CharField(max_length=10, choices=[("email", "Email"), ("sms", "SMS")], default="email")
    sms_configuration = models.ForeignKey(ProviderConfig, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], condition=models.Q(branch__isnull=True), name="signing_tenant_notifications"),
            models.UniqueConstraint(fields=["tenant", "branch"], condition=models.Q(branch__isnull=False), name="signing_branch_notifications"),
        ]


class MessageDelivery(Scoped):
    configuration = models.ForeignKey(ProviderConfig, on_delete=models.PROTECT)
    request = models.ForeignKey(SigningRequest, on_delete=models.PROTECT, null=True, blank=True)
    signatory = models.ForeignKey(Signatory, on_delete=models.PROTECT, null=True, blank=True)
    purpose = models.CharField(max_length=30)
    idempotency_key = models.CharField(max_length=120, unique=True)
    recipient_ciphertext = models.TextField()
    message_ciphertext = models.TextField()
    status = models.CharField(max_length=20, default="pending")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    provider_reference = models.CharField(max_length=200, blank=True)
    response_code = models.PositiveIntegerField(null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)
