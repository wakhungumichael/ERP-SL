"""Portable private-file packages with verifiable manifests, not certification."""
import hashlib
import json
import zipfile
from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile

from django.http import FileResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from .inspection import inspection_blocker


def preservation_package(document, user):
    if document.record_status == "disposed":
        raise PermissionDenied("Disposed record files cannot be exported.")
    versions = list(document.versions.order_by("number"))
    if len(versions) > 100 or sum(v.size_bytes for v in versions) > 200 * 1024 * 1024 or document.events.count() > 1000:
        raise ValidationError("This document exceeds the interactive package limit. Ask an administrator to use the tenant backup procedure.")
    temporary = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    from .access import filter_event_document_references
    manifest = {"format": "sl-erp-record-package-v1", "document_id": document.pk, "reference": document.reference,
                "title": document.title, "exported_at": timezone.now().isoformat(),
                "note": "Integrity manifest and repository evidence. Related record and work references in events are limited to the exporter's current access. This package is not immutable storage, a destruction certificate or preservation certification.", "versions": [],
                "events": filter_event_document_references(list(document.events.order_by("id").values("action", "actor__username", "reason", "created_at", "snapshot")), user)}
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for version in versions:
                if blocker := inspection_blocker(version):
                    raise PermissionDenied(blocker)
                name = PurePosixPath(version.original_name.replace("\\", "/")).name
                path = f"versions/{version.number:04d}/{name}"
                digest = hashlib.sha256()
                try:
                    with version.file.open("rb") as source, archive.open(path, "w") as target:
                        for chunk in source.chunks():
                            digest.update(chunk)
                            target.write(chunk)
                except (OSError, ValueError):
                    raise ValidationError("A stored version is unavailable. Ask the custodian to restore it.")
                if digest.hexdigest() != version.sha256:
                    raise ValidationError("A stored version failed integrity verification. Package export was stopped.")
                manifest["versions"].append({"number": version.number, "path": path, "sha256": version.sha256,
                                             "size_bytes": version.size_bytes, "content_type": version.content_type,
                                             "approval_status": version.approval_status, "inspection": version.inspection})
            from django.core.serializers.json import DjangoJSONEncoder
            archive.writestr("manifest.json", json.dumps(manifest, cls=DjangoJSONEncoder, indent=2))
        temporary.seek(0)
        response = FileResponse(temporary, as_attachment=True, filename=f"record-{document.pk}-preservation.zip", content_type="application/zip")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        temporary.close()
        raise
