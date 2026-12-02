"""Readiness and explanations shared by the API and records workspace."""
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .metadata import effective_class, lineage, validate_metadata


def requirements(data_class):
    result = {}
    for node in lineage(data_class):
        result.update(node.standard_requirements)
    return result


def readiness(document, user):
    # Collect all correctable blockers, rather than stopping at the first one.
    errors = {}
    for key, required in requirements(effective_class(document)).items():
        if required and not getattr(document, key, None):
            errors[key] = "Complete this required detail."
    try:
        validate_metadata(document, complete=True)
    except ValidationError as exc:
        if isinstance(exc.detail, dict):
            metadata = exc.detail.get("metadata", {})
            errors.update({f"metadata.{k}": str(v) for k, v in metadata.items()} if isinstance(metadata, dict) else {})
            errors.update({k: str(v) for k, v in exc.detail.items() if k != "metadata"})
    if not document.current_version:
        errors["file"] = "Upload a file."
    if document.current_version:
        from .inspection import inspection_blocker
        version = document.versions.filter(number=document.current_version).first()
        if version and (blocker := inspection_blocker(version)):
            errors["file_inspection"] = blocker
    submission = dict(errors)
    if document.checked_out_by_id:
        submission["checkout"] = "Check in the document before submitting or declaring."
    declaration = document.events.filter(action="declare").first()
    policy = declaration.snapshot.get("retention_policy", {}) if declaration else {}
    disposition = []
    if document.record_status not in {"record", "archived", "disposition_pending"}:
        disposition.append("Declare an official record first.")
    if document.legal_holds.filter(released_at__isnull=True).exists():
        disposition.append("Release all active legal holds before disposition.")
    if not document.retention_due or document.retention_due > timezone.localdate():
        disposition.append("The retention period has not expired.")
    if policy.get("final_action", getattr(document.retention_schedule, "final_action", None)) != "dispose":
        disposition.append("The retention policy does not authorize disposal.")
    proposal = document.events.filter(action="request-disposition").first()
    if document.record_status == "disposition_pending" and proposal and proposal.actor_id == user.pk:
        disposition.append("A different authorized officer must approve this request.")
    return {"registration": errors, "submission": submission, "disposition": disposition,
            "disposition_requested_by": proposal.actor.get_full_name() or proposal.actor.username if proposal and proposal.actor else None,
            "retention_policy": policy}
