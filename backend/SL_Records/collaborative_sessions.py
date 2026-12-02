"""Document-bound collaborative Office sessions and version commits."""
from pathlib import Path
from io import BytesIO
import hashlib
import zipfile
from django.db import transaction
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .access import require, require_edit, visible_documents
from .models import CollaborativeOfficeSession, Document
from .preview import verified_bytes
from .services import add_version, ensure_mutable, event
from .office_formats import EDIT_FORMATS, OOXML_PARTS


@transaction.atomic
def join_office_session(document_id, actor):
    """Allocate or join a session under the document row lock.

    Callers must gate access until the editor and callback flow is validated.
    """
    require(actor, 'change_document')
    visible = visible_documents(actor).filter(pk=document_id).values('pk')
    document = Document.objects.select_for_update().filter(pk__in=visible).first()
    if not document:
        raise ValidationError('Document is unavailable.')
    require_edit(actor, document)
    ensure_mutable(document)
    if document.legal_holds.filter(released_at__isnull=True).exists():
        raise ValidationError('A legal hold prevents editing.')
    version = document.versions.filter(number=document.current_version).first()
    if not version or Path(version.original_name).suffix.lower().lstrip('.') not in EDIT_FORMATS:
        raise ValidationError('Choose a DOCX, XLSX, PPTX or CSV document.')
    verified_bytes(version)
    current = CollaborativeOfficeSession.objects.select_for_update().filter(document=document, status='active').first()
    if current:
        if (current.version != document.current_version or current.revision != document.revision
                or document.checked_out_by_id != current.owner_id or document.checked_out_at != current.checkout_at):
            raise ValidationError('The editing session is no longer current; contact the records custodian.')
        current.participants.add(actor)
        return current, False
    if document.checked_out_by_id:
        raise ValidationError('Check in the existing checkout before editing.')
    document.checked_out_by, document.checked_out_at = actor, timezone.now()
    document.save(update_fields=['checked_out_by', 'checked_out_at'])
    event(document, actor, 'checkout', 'Collaborative Office editing session.')
    current = CollaborativeOfficeSession.objects.create(tenant=document.tenant, document=document, owner=actor,
        version=document.current_version, revision=document.revision, checkout_at=document.checked_out_at)
    current.participants.add(actor)
    return current, True


@transaction.atomic
def commit_office_session(session_id, actor, body, reason, *, filetype=None):
    """Commit bytes only after a caller authenticated the final server callback.

    The caller is responsible for authenticating the callback and identifying
    the editing participant before invoking this service.
    """
    require(actor, 'change_document')
    candidate = CollaborativeOfficeSession.objects.filter(pk=session_id).values('document_id').first()
    if not candidate:
        raise ValidationError('Editing session is unavailable.')
    visible = visible_documents(actor).filter(pk=candidate['document_id']).values('pk')
    document = Document.objects.select_for_update().filter(pk__in=visible).first()
    if not document:
        raise ValidationError('Document is unavailable.')
    # Keep the lock order identical to join_office_session: document, session.
    session = CollaborativeOfficeSession.objects.select_for_update().filter(pk=session_id, document=document).first()
    if not session or not session.participants.filter(pk=actor.pk).exists():
        raise ValidationError('Editing session is unavailable.')
    require_edit(actor, document)
    if session.status == 'committed':
        return session.committed_version, False
    if session.status != 'active':
        raise ValidationError('The editing session is no longer active.')
    ensure_mutable(document)
    if document.legal_holds.filter(released_at__isnull=True).exists():
        raise ValidationError('A legal hold prevents saving edits.')
    if (document.current_version != session.version or document.revision != session.revision
            or document.checked_out_by_id != session.owner_id or document.checked_out_at != session.checkout_at):
        raise ValidationError('The document changed during editing. Preserve the working copy and review the conflict.')
    original = document.versions.get(number=session.version)
    verified_bytes(original)
    if not isinstance(body, bytes) or not 0 < len(body) <= 20 * 1024 * 1024:
        raise ValidationError('The edited file is empty or exceeds the 20 MiB limit.')
    suffix = Path(original.original_name).suffix.lower().lstrip('.')
    result_type = filetype if filetype is not None else suffix
    if not isinstance(result_type, str) or result_type not in ({'csv', 'xlsx'} if suffix == 'csv' else {suffix}):
        raise ValidationError('The document server returned an unexpected file format.')
    filename, content_type = original.original_name, original.content_type
    if result_type == 'csv':
        try:
            encoding = 'utf-16' if body.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            text = body.decode(encoding)
            if '\x00' in text or body.startswith(b'PK'):
                raise ValueError()
        except (UnicodeError, ValueError):
            raise ValidationError('The saved CSV is not valid Unicode text. Preserve the working copy and contact the records custodian.')
        content_type = 'text/csv'
    else:
        main_part = OOXML_PARTS.get(result_type)
        try:
            with zipfile.ZipFile(BytesIO(body)) as archive:
                names = set(archive.namelist())
                if not main_part or '[Content_Types].xml' not in names or main_part not in names:
                    raise ValidationError('The edited file is not a valid Office package of the original type.')
        except (zipfile.BadZipFile, ValueError):
            raise ValidationError('The edited file is not a valid Office package.')
        if suffix == 'csv':
            # Some server configurations return native XLSX. Never label it CSV.
            filename = str(Path(filename).with_suffix('.xlsx'))
            content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    changed = hashlib.sha256(body).hexdigest() != original.sha256
    if changed and not str(reason).strip():
        raise ValidationError('Describe the changes before saving.')
    document.checked_out_by = document.checked_out_at = None
    document.save(update_fields=['checked_out_by', 'checked_out_at'])
    if changed:
        result = add_version(document, SimpleUploadedFile(filename, body, content_type=content_type), actor, reason=reason)
        number = result.number
    else:
        number = original.number
        event(document, actor, 'checkin', 'Collaborative Office session closed without changes.')
    session.status, session.committed_version = 'committed', number
    session.save(update_fields=['status', 'committed_version', 'updated_at'])
    return number, changed
