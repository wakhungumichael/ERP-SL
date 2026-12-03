import hashlib
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from Platform_Core.models import Tenant
from .metadata import effective_class, lineage, template, validate_metadata
from .models import Document, DocumentEvent, DocumentVersion, NumberingSequence


def event(document, actor, action, reason="", *, details=None):
    """Append a classification and template snapshot, preserving historical labels."""
    document.revision += 1
    document.save(update_fields=["revision", "updated_at"])
    snapshot = {f.name: f.value_from_object(document) for f in Document._meta.fields if f.name not in {"created_at", "updated_at"}}
    from django.core.serializers.json import DjangoJSONEncoder
    import json
    snapshot["template"] = template(effective_class(document))
    snapshot["classification_path"] = [{"id": n.pk, "code": n.code, "name": n.name} for n in lineage(document.classification)]
    from .classification import ClassificationGraph
    snapshot["classification_locations"] = ClassificationGraph(document.tenant_id).locations(document.classification_id) if document.classification_id else []
    snapshot["labels"] = {"owner": document.owner.get_full_name() or document.owner.username,
        "custodian": (document.custodian.get_full_name() or document.custodian.username) if document.custodian else "Not assigned",
        "data_class": effective_class(document).name if effective_class(document) else "Not set",
        "retention_schedule": document.retention_schedule.name if document.retention_schedule else "Not set"}
    snapshot["related_documents"] = list(document.related_documents.values_list("pk", flat=True))
    snapshot["links"] = list(document.links.values("project_id", "task_id", "milestone_id", "issue_id", "purpose"))
    snapshot["standard_requirements"] = {}
    for category in lineage(effective_class(document)):
        snapshot["standard_requirements"].update(category.standard_requirements)
    if document.retention_schedule_id:
        schedule = document.retention_schedule
        snapshot["retention_policy"] = {"id": schedule.pk, "name": schedule.name, "retention_days": schedule.retention_days, "trigger": schedule.trigger, "final_action": schedule.final_action}
    if hasattr(document, "registry"):
        entry = document.registry
        snapshot["registry"] = {f.name: f.value_from_object(entry) for f in entry._meta.fields if f.name != "document"}
    if details:
        snapshot["action_details"] = details
    snapshot = json.loads(json.dumps(snapshot, cls=DjangoJSONEncoder))
    result = DocumentEvent.objects.create(document=document, actor=actor, action=action, reason=reason, snapshot=snapshot)
    from Platform_Core.audit import log_business_event
    log_business_event(event_group="data_lifecycle", event_type=f"records_{action}", tenant=document.tenant,
        actor=actor, obj=document, branch=document.branch, note=f"Records action: {action}.",
        metadata={"document_id": document.pk, "revision": document.revision, "event_id": result.pk,
                  **({"content_change": details["content_change"]} if details and "content_change" in details else {})})
    from .search import update_search
    update_search(document)
    return result


def next_reference(tenant, *, department="", document_type="", direction=""):
    # Tenant lock also serializes sequence creation and first use after year rollover.
    Tenant.objects.select_for_update().get(pk=tenant.pk)
    candidates = NumberingSequence.objects.filter(tenant=tenant, department__in=["", department], document_type__in=["", document_type], direction__in=["", direction])
    sequence = max(candidates, key=lambda s: (bool(s.department) + bool(s.document_type) + bool(s.direction), -s.pk), default=None)
    if sequence is None:
        sequence = NumberingSequence.objects.create(tenant=tenant, name="Default documents", prefix="DOC")
    year = timezone.localdate().year
    if sequence.year != year:
        sequence.year, sequence.next_number = year, 1
    while True:
        reference = f"{sequence.prefix}/{year}/{sequence.next_number:0{sequence.padding}d}"
        sequence.next_number += 1
        if not Document.objects.filter(tenant=tenant, reference=reference).exists():
            break
    sequence.save()
    return reference


def ensure_mutable(document):
    if document.record_status in {"record", "archived", "disposition_pending", "disposed"}:
        raise ValidationError("Official, archived and disposition records cannot be edited or replaced.")
    if document.workflow_status == "in_progress":
        raise ValidationError("Complete or reject the approval workflow before changing this document.")


def validate_registration(document):
    errors = {}
    try:
        validate_metadata(document, complete=True)
    except ValidationError as exc:
        errors.update(exc.detail)
    if document.current_version:
        from .inspection import inspection_blocker
        version = document.versions.filter(number=document.current_version).first()
        if version and (blocker := inspection_blocker(version)):
            errors["file_inspection"] = blocker
    if not document.current_version:
        errors["file"] = "Upload a file before registration."
    if errors:
        raise ValidationError(errors)


@transaction.atomic
def add_version(document, upload, actor, *, reason, description="", is_signed=False, preserve_project_upload=False, capture_settings=None):
    document = Document.objects.select_for_update().get(pk=document.pk)
    ensure_mutable(document)
    if document.checked_out_by_id and document.checked_out_by_id != actor.pk:
        raise ValidationError("This document is checked out by another user.")
    if not str(reason).strip():
        raise ValidationError({"change_reason": "Describe the reason for this version."})
    if upload.size > getattr(settings, "RECORDS_MAX_UPLOAD_BYTES", 20 * 1024 * 1024) or not upload.size:
        raise ValidationError({"file": "Upload a nonempty file of 20 MB or smaller."})
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    checksum = digest.hexdigest()
    upload.seek(0)
    if document.versions.filter(sha256=checksum).exists():
        raise ValidationError({"file": "This file already exists in this document's version history."})
    from .access import visible_documents
    # Legacy project attachments may contain the same bytes under distinct
    # attachment identities. This internal-only compatibility flag applies only
    # to a project's initial capture; repository uploads retain duplicate checks.
    compatible_project_capture = preserve_project_upload and document.project_access_only and document.current_version == 0
    if not compatible_project_capture and visible_documents(actor).filter(versions__sha256=checksum).exclude(pk=document.pk).exists():
        raise ValidationError({"file": "An identical file already exists in a document you can access. Link that document instead."})
    version = DocumentVersion(
        document=document, number=document.current_version + 1, file=upload,
        original_name=upload.name[:255], content_type=(getattr(upload, "content_type", "") or "")[:120],
        size_bytes=upload.size, sha256=checksum, change_reason=reason,
        description=description, is_signed=is_signed, uploaded_by=actor, capture_settings=capture_settings if capture_settings is not None else document.capture_settings,
    )
    # Text extraction at capture is bounded. PDF/image OCR runs explicitly in a worker/command.
    if version.original_name.lower().endswith((".txt", ".csv", ".md")):
        version.extracted_text = upload.read(2 * 1024 * 1024).decode("utf-8", errors="replace").replace("\x00", "")
        version.extraction_status = "complete"
        upload.seek(0)
    if getattr(settings, "RECORDS_CLAMD_HOST", "") or getattr(settings, "RECORDS_MALWARE_SCANNER", "") or getattr(settings, "RECORDS_REQUIRE_MALWARE_SCAN", False) or getattr(settings, "RECORDS_REQUIRE_VALID_SIGNATURE", False):
        version.extracted_text = ""
        version.extraction_status = "pending"
    version.save()
    document.current_version = version.number
    document.checked_out_by = None
    document.checked_out_at = None
    document.workflow_status, document.workflow_stage = "draft", ""
    document.save()
    previous = document.versions.filter(number=version.number - 1).first()
    event(document, actor, "version_added", reason, details={"content_change": {
        "from_version": previous.number if previous else None, "to_version": version.number,
        "before_sha256": previous.sha256 if previous else None, "after_sha256": version.sha256,
    }})
    return version


def set_retention(document):
    schedule = document.retention_schedule
    if not schedule:
        for category in reversed(lineage(effective_class(document))):
            if category.retention_schedule_id:
                schedule = category.retention_schedule
                break
    if schedule:
        document.retention_schedule = schedule
        start = document.declared_at if schedule.trigger == "declaration" else document.registered_at
        if start:
            document.retention_due = start.date() + timedelta(days=schedule.retention_days)


@transaction.atomic
def sync_workflow(item, decision, actor):
    document = Document.objects.select_for_update().filter(pk=item.entity_id, tenant=item.tenant).first()
    if not document:
        return
    expected = (item.metadata or {}).get("records_version")
    if expected != document.current_version:
        raise ValidationError("This approval belongs to a previous document version.")
    if document.record_status not in {"draft", "registered"}:
        raise ValidationError("This record no longer accepts approval decisions.")
    document.workflow_status = {"in_progress": "in_progress", "reject": "rejected", "complete": "approved"}[decision]
    document.workflow_stage = item.node_definition.name if decision == "in_progress" and item.node_definition_id else document.workflow_status.title()
    document.save()
    if decision in {"reject", "complete"}:
        document.versions.filter(number=document.current_version).update(approval_status=document.workflow_status)
    event(document, actor, f"workflow_{document.workflow_status}")


def prepare_workflow(user, tenant, entity_id):
    from django.shortcuts import get_object_or_404
    from .access import require, require_edit, visible_documents
    require(user, "change_document")
    document = get_object_or_404(Document.objects.select_for_update().filter(pk__in=visible_documents(user).values("pk")), pk=entity_id, tenant=tenant)
    require_edit(user, document)
    ensure_mutable(document)
    validate_registration(document)
    if document.checked_out_by_id:
        raise ValidationError("Check in this document before submitting it for approval.")
    return document
