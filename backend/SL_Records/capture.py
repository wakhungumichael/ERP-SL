"""Vendor-neutral intake of scanner-produced files; no device driver claims."""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from Platform_API.modules.mixins import tenant_or_403
from Platform_Core.platform import get_active_tenant_module_slugs
from .access import require
from .models import CaptureProfile, ScanReceipt

SCAN_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp"}
LANGUAGES = re.compile(r"^[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$")


def scan_sources(tenant):
    return {alias: source for alias, source in getattr(settings, "RECORDS_SCAN_SOURCES", {}).items()
            if isinstance(source, dict) and source.get("tenant") == tenant.code}


def profile_defaults(profile, payload):
    defaults = {"data_class": profile.data_class_id, "classification": profile.classification_id,
                "department": profile.department, "confidentiality": profile.confidentiality}
    if profile.direction:
        defaults["direction"] = profile.direction
    if profile.branch_id:
        defaults["branch"] = profile.branch_id
    return {**defaults, **payload}


def profile_snapshot(profile):
    return {"profile_id": profile.pk, "profile_name": profile.name, "ocr_enabled": profile.ocr_enabled,
            "ocr_language": profile.ocr_language, "max_pages": profile.max_pages}


def get_profile(tenant, value):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not str(value).isdigit():
        raise ValidationError({"capture_profile": "Choose an active capture profile."})
    profile = CaptureProfile.objects.filter(tenant=tenant, pk=value, is_active=True).first()
    if profile is None:
        raise ValidationError({"capture_profile": "Choose an active profile in this organization."})
    return profile


def capture_health(tenant):
    executable = shutil.which(getattr(settings, "RECORDS_TESSERACT_COMMAND", "tesseract"))
    languages = []
    working = False
    if executable:
        try:
            result = subprocess.run([executable, "--list-langs"], capture_output=True, timeout=5, check=True)
            languages = [line for line in result.stdout.decode(errors="replace").splitlines() if re.fullmatch(r"[A-Za-z0-9_]+", line)]
            working = True
        except (OSError, subprocess.SubprocessError):
            pass
    return {"ocr_engine": "ready" if working else "missing_or_unavailable", "languages": languages,
            "office_converter": "ready" if shutil.which(getattr(settings, "RECORDS_OFFICE_CONVERTER", "soffice")) else "missing",
            "pdf_renderer": "ready" if shutil.which(getattr(settings, "RECORDS_PDFTOPPM_COMMAND", "pdftoppm")) else "missing",
            "folder_aliases": sorted(scan_sources(tenant)),
            "adapters": {"file_upload": "available", "folder_intake": "available",
                         "windows_wia": "local_station_helper", "linux_sane": "local_station_helper",
                         "escl_wsd": "requires_sane_network_backend", "twain_only": "external_capture_software_required"},
            "note": "Health checks run on this API host. Check the indexing worker separately if it runs on another host. No scanner device is tested here."}


def import_scan_folder(profile, actor, *, apply=False, limit=25, settle_seconds=30):
    tenant = tenant_or_403(actor)
    if tenant is None or tenant.pk != profile.tenant_id:
        raise PermissionDenied("Select the profile's organization for the intake user first.")
    if not actor.is_active:
        raise PermissionDenied("Use an active intake user.")
    if not actor.is_superuser and "records" not in get_active_tenant_module_slugs(tenant):
        raise PermissionDenied("EDRMS is not enabled for this organization.")
    require(actor, "add_document")
    require(actor, "view_document")
    if not profile.is_active or not profile.folder_alias:
        raise ValidationError("Choose an active profile with a folder alias.")
    source = scan_sources(tenant).get(profile.folder_alias, {})
    if not source.get("enabled", False) or not source.get("path"):
        raise ValidationError("This folder alias has not been enabled by the server operator.")
    root = Path(source["path"]).resolve(strict=True)
    public = Path(settings.MEDIA_ROOT).resolve()
    if root == public or public in root.parents or not root.is_dir():
        raise ValidationError("The scan inbox must be a private directory outside public media.")
    counts = {"candidates": 0, "captured": 0, "already_imported": 0, "not_ready": 0, "rejected": 0}
    # No recursion, no arbitrary client-supplied paths, no deletion of originals.
    import itertools
    for path in itertools.islice(root.iterdir(), 1000):
        if counts["candidates"] >= max(1, min(100, limit)):
            break
        if path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        try:
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode) or path.is_symlink():
                raise ValueError("Not a regular file")
            if time.time() - before.st_mtime < max(0, settle_seconds):
                counts["not_ready"] += 1
                continue
            max_bytes = min(getattr(settings, "RECORDS_MAX_UPLOAD_BYTES", 20 * 1024 * 1024), 20 * 1024 * 1024)
            if not 0 < before.st_size <= max_bytes:
                raise ValueError("Invalid size")
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(path, flags), "rb") as file:
                if os.fstat(file.fileno()).st_ino != before.st_ino:
                    raise ValueError("File changed")
                body = file.read(max_bytes + 1)
                after = os.fstat(file.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or len(body) != before.st_size:
                counts["not_ready"] += 1
                continue
            digest = hashlib.sha256(body).hexdigest()
            with transaction.atomic():
                locked = CaptureProfile.objects.select_for_update().get(pk=profile.pk, is_active=True)
                if locked.folder_alias != profile.folder_alias:
                    raise ValidationError("Profile changed; retry intake.")
                if ScanReceipt.objects.filter(profile=locked, sha256=digest).exists():
                    counts["already_imported"] += 1
                    continue
                counts["candidates"] += 1
                if not apply:
                    continue
                _capture_scan(locked, actor, path.name, body, digest)
                counts["captured"] += 1
        except (OSError, ValueError, ValidationError):
            counts["rejected"] += 1
    return counts


def _capture_scan(profile, actor, name, body, digest, *, reason="Scanner folder intake"):
    from Platform_API.modules.records.serializers import DocumentSerializer
    from .services import add_version, event, next_reference
    from types import SimpleNamespace
    from Platform_Core.models import OrganizationMembership
    membership = OrganizationMembership.objects.filter(user=actor, tenant=profile.tenant, is_active=True).first()
    data = profile_defaults(profile, {"title": Path(name).stem[:255] or "Scanned document"})
    if "branch" not in data and membership and membership.branch_id:
        data["branch"] = membership.branch_id
    serializer = DocumentSerializer(data=data, context={"tenant": profile.tenant, "request": SimpleNamespace(user=actor)})
    serializer.is_valid(raise_exception=True)
    reference = next_reference(profile.tenant, department=profile.department, direction=profile.direction)
    document = serializer.save(tenant=profile.tenant, reference=reference, created_by=actor, owner=actor, capture_settings=profile_snapshot(profile))
    event(document, actor, "captured", reason)
    version = add_version(document, SimpleUploadedFile(name, body), actor, reason=reason, capture_settings=profile_snapshot(profile))
    try:
        ScanReceipt.objects.create(tenant=profile.tenant, profile=profile, sha256=digest, original_name=name[:255], document=document)
    except Exception:
        version.file.delete(save=False)
        raise
