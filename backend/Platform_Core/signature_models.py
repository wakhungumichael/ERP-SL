"""Shared signing state. No certificate passwords or private keys belong here."""
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models


def signature_storage():
    return FileSystemStorage(location=getattr(settings, "DIGITAL_SIGNATURE_STORAGE_ROOT",
        Path(settings.MEDIA_ROOT).parent / "private_records"))


def signature_upload(instance, filename):
    # Do not include user filenames or arbitrary module identifiers in paths.
    return f"signatures/{instance.tenant_id}/{instance.pk}/{uuid.uuid4().hex}.pdf"


class DigitalSigningPolicy(models.Model):
    tenant = models.OneToOneField("Platform_Core.Tenant", on_delete=models.CASCADE, related_name="signing_policy")
    enabled = models.BooleanField(default=False)
    provider = models.CharField(max_length=20, choices=[("external", "Externally signed PDF"), ("pkcs12", "Managed certificate")], default="external")
    profile_key = models.CharField(max_length=80, blank=True)
    instructions = models.CharField(max_length=1000, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [("manage_digital_signatures", "Can configure digital signatures")]


class DigitalSignatureRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("Platform_Core.Tenant", on_delete=models.PROTECT)
    title = models.CharField(max_length=255)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_digital_signatures")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assigned_digital_signatures")
    source_module = models.CharField(max_length=80, default="platform-core")
    source_id = models.CharField(max_length=80, blank=True)
    source_version = models.PositiveIntegerField(null=True, blank=True)
    source_sha256 = models.CharField(max_length=64)
    original_file = models.FileField(storage=signature_storage, upload_to=signature_upload, max_length=500)
    signed_file = models.FileField(storage=signature_storage, upload_to=signature_upload, max_length=500, blank=True)
    signed_sha256 = models.CharField(max_length=64, blank=True)
    signed_record_version = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, default="pending", choices=[("pending", "Awaiting signature"), ("signed", "Signed and verified"), ("declined", "Declined"), ("cancelled", "Cancelled")])
    reason = models.CharField(max_length=1000)
    response_note = models.CharField(max_length=1000, blank=True)
    verification = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        permissions = [("request_digital_signature", "Can request digital signatures"),
                       ("apply_digital_signature", "Can apply digital signatures")]
