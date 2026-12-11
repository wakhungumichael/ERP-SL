"""Shared, version-pinned signing. Module adapters own their access rules.

PDF originals remain immutable. Private keys are provisioned by the operator,
not uploaded through organization settings or delivered in product packages.
"""
import hashlib
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from Platform_API.modules.mixins import has_active_permission, tenant_or_403
from .audit import log_business_event
from .models import DigitalSignatureRequest, DigitalSigningPolicy, OrganizationMembership, SystemNotification
from .signature_verification import verify_pdf_signature

MAX_BYTES = 20 * 1024 * 1024


def require_permission(user, action):
    if not has_active_permission(user, f"Platform_Core.{action}_digital_signature"):
        raise PermissionDenied("Your selected role cannot perform this signing action.")


def profile_for(tenant, policy):
    registry = getattr(settings, "DIGITAL_SIGNATURE_PROFILES", {})
    profile = registry.get(policy.profile_key, {}) if isinstance(registry, dict) else {}
    # A profile belongs to exactly one organization, including in a shared SaaS.
    return profile if profile.get("tenant_code") == tenant.code else {}


def trust_roots(profile):
    return profile.get("trust_roots") or getattr(settings, "DOCUMENT_SIGNATURE_TRUST_ROOTS", [])


def policy_status(tenant):
    policy = DigitalSigningPolicy.objects.filter(tenant=tenant).first() or DigitalSigningPolicy(tenant=tenant)
    profile = profile_for(tenant, policy)
    ready = False
    message = "An administrator must enable digital signatures and configure trusted certificates."
    if policy.enabled:
        roots = trust_roots(profile)
        if not profile:
            message = "Choose a certificate profile provisioned for this organization."
        elif not roots or not all(Path(root).is_file() for root in roots):
            message = "An administrator must configure the trusted signing certificates."
        elif policy.provider == "external":
            ready, message = True, "Download the original, sign it with your certificate, then return the signed PDF."
        else:
            try:
                load_signer(profile)
                ready, message = True, "Managed certificate signing is ready."
            except ValidationError as exc:
                message = str(exc.detail[0])
    return policy, profile, ready, message


def load_signer(profile):
    try:
        from pyhanko.sign.signers import SimpleSigner
        password_name = profile.get("password_env", "")
        password = os.environ.get(password_name, "") if password_name else ""
        if not password:
            raise ValueError("Missing certificate password")
        signer = SimpleSigner.load_pkcs12(profile["pkcs12_path"], passphrase=password.encode())
        if signer is None:
            raise ValueError("Certificate cannot be opened")
        validity = signer.signing_cert["tbs_certificate"]["validity"]
        now = timezone.now()
        if not validity["not_before"].native <= now <= validity["not_after"].native:
            raise ValueError("Certificate is not current")
        return signer
    except Exception:
        # Never expose key paths, passwords or library error details to clients.
        raise ValidationError("The managed signing certificate is unavailable or expired. Ask an administrator to repair it.") from None


def record_source(user, tenant, source_id, *, lock=False, edit=False):
    from SL_ERP.product import includes_app
    from .platform import get_active_tenant_module_slugs
    if not includes_app("SL_Records") or "records" not in get_active_tenant_module_slugs(tenant):
        raise PermissionDenied("EDRMS is not enabled for this organization.")
    from SL_Records.access import visible_documents, require_edit
    from SL_Records.services import ensure_mutable
    qs = visible_documents(user).filter(tenant=tenant, pk=source_id)
    document = (qs.select_for_update() if lock else qs).first()
    if document is None:
        raise PermissionDenied("You no longer have access to this document.")
    if document.record_status == "disposed":
        raise PermissionDenied("Disposed files cannot be retrieved or signed.")
    if edit:
        require_edit(user, document)
        ensure_mutable(document)
        if document.legal_holds.filter(released_at__isnull=True).exists():
            raise ValidationError("A document on legal hold cannot receive a signed replacement.")
        if document.checked_out_by_id:
            raise ValidationError("Finish editing and check in this document before requesting a signature.")
    return document


def check_access(item, user, tenant, *, edit=False):
    if item.tenant_id != tenant.pk or user.pk not in {item.requested_by_id, item.assigned_to_id}:
        raise PermissionDenied("This signature request is not assigned to you or requested by you.")
    if item.source_module == "records":
        document = record_source(user, tenant, item.source_id, lock=edit, edit=edit)
        if edit:
            version = document.versions.filter(number=document.current_version).first()
            if document.current_version != item.source_version or not version or version.sha256 != item.source_sha256:
                raise ValidationError("The document has changed. Cancel this request and request a signature for the current version.")
        return document
    return None


def check_pdf(body):
    if not body or len(body) > MAX_BYTES:
        raise ValidationError("Choose a nonempty PDF of 20 MB or smaller.")
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        reader = PdfFileReader(BytesIO(body))
        if reader.encrypted:
            raise ValueError("Encrypted PDF")
        # Resolve the page tree as well as the file header.
        if not reader.root["/Pages"]["/Count"]:
            raise ValueError("No pages")
    except Exception:
        raise ValidationError("This PDF cannot be signed safely. Export a fresh, unencrypted PDF and try again.") from None


def scan_pdf(path):
    from .malware import scan_with_clamd
    if not getattr(settings, "RECORDS_CLAMD_HOST", "") or scan_with_clamd(path) != "clean":
        raise ValidationError("The file must pass the private virus scanner before it can enter the signing flow.")


def audit(item, actor, action):
    log_business_event(event_group="data_lifecycle", event_type=f"digital_signature_{action}",
        tenant=item.tenant, actor=actor, obj=item, metadata={"request_id": str(item.pk),
            "source_module": item.source_module, "source_id": item.source_id,
            "source_version": item.source_version, "source_sha256": item.source_sha256,
            "signed_sha256": item.signed_sha256, "status": item.status})


@transaction.atomic
def request_signature(*, user, tenant, signer_id, title, reason, record_id=None, upload=None, expected_version=None):
    require_permission(user, "request")
    policy, profile, ready, message = policy_status(tenant)
    if not ready:
        raise ValidationError(message)
    membership = OrganizationMembership.objects.select_related("user").filter(
        tenant=tenant, user_id=signer_id, is_active=True, user__is_active=True).first()
    selected = tenant_or_403(membership.user) if membership else None
    if not membership or not selected or selected.pk != tenant.pk or not has_active_permission(membership.user, "Platform_Core.apply_digital_signature"):
        raise ValidationError({"signer": "Choose an authorized signer with this organization selected."})
    signer = membership.user
    if policy.provider == "external" and str(signer.pk) not in profile.get("signer_certificates", {}):
        raise ValidationError({"signer": "Register this signer's certificate before requesting a signature."})
    if policy.provider == "pkcs12" and profile.get("identity", "organization") == "individual" and profile.get("user_id") != signer.pk:
        raise ValidationError({"signer": "Choose the owner of this personal signing certificate."})
    if not title.strip() or not reason.strip():
        raise ValidationError("Enter a title and the reason for signing.")
    document = record_source(user, tenant, record_id, lock=True, edit=True) if record_id else None
    source_version = None
    if document:
        record_source(signer, tenant, record_id, edit=True)
        if expected_version != document.current_version:
            raise ValidationError("The document version has changed. Refresh before requesting a signature.")
        source = document.versions.filter(number=document.current_version).first()
        if not source or not source.original_name.lower().endswith(".pdf"):
            raise ValidationError("Export an unencrypted PDF before requesting a signature.")
        from SL_Records.inspection import inspection_blocker
        if inspection_blocker(source) or (source.inspection or {}).get("malware") != "clean":
            raise ValidationError("Run the document's file checks before requesting a signature.")
        with source.file.open("rb") as stream:
            body = stream.read(MAX_BYTES + 1)
        if hashlib.sha256(body).hexdigest() != source.sha256:
            raise ValidationError("The original file no longer matches its saved reference.")
        source_version = source.number
        title = document.title
    elif upload:
        body = upload.read(MAX_BYTES + 1)
    else:
        raise ValidationError("Choose a PDF to sign.")
    check_pdf(body)
    with TemporaryDirectory(prefix="signing-intake-") as directory:
        path = Path(directory) / "original.pdf"
        path.write_bytes(body)
        scan_pdf(path)
    item = DigitalSignatureRequest(tenant=tenant, requested_by=user, assigned_to=signer,
        title=title[:255], reason=reason[:1000], source_module="records" if document else "platform-core",
        source_id=str(document.pk) if document else "", source_version=source_version,
        source_sha256=hashlib.sha256(body).hexdigest())
    try:
        item.original_file.save("original.pdf", ContentFile(body), save=False)
        item.save()
        audit(item, user, "requested")
        SystemNotification.objects.create(tenant=tenant, recipient=signer, category="workflow",
            title="Digital signature requested", message="A PDF is awaiting your review and signature.",
            route_path=f"/platform/signatures?request={item.pk}")
    except Exception:
        if item.original_file.name:
            item.original_file.delete(save=False)
        raise
    return item


@transaction.atomic
def finish_request(*, item_id, tenant, user, action, reason="", upload=None, confirmed=False):
    item = DigitalSignatureRequest.objects.select_for_update().get(pk=item_id, tenant=tenant)
    check_access(item, user, tenant)
    if item.status != "pending":
        raise ValidationError("This signature request has already been completed or closed.")
    if action == "cancel":
        require_permission(user, "request")
        if item.requested_by_id != user.pk:
            raise PermissionDenied("Only the requester can cancel this request.")
        item.status = "cancelled"
    else:
        require_permission(user, "apply")
        if item.assigned_to_id != user.pk:
            raise PermissionDenied("Only the assigned signer can complete this request.")
        if action == "decline":
            if not reason.strip():
                raise ValidationError("Explain why you are declining this request.")
            item.status = "declined"
        elif action == "sign":
            if not confirmed:
                raise ValidationError("Review the original PDF and confirm that you authorize this signature.")
            document = check_access(item, user, tenant, edit=True)
            policy, profile, ready, message = policy_status(tenant)
            if not ready:
                raise ValidationError(message)
            with item.original_file.open("rb") as stream:
                original = stream.read(MAX_BYTES + 1)
            if hashlib.sha256(original).hexdigest() != item.source_sha256:
                raise ValidationError("The original file has changed. Contact your administrator.")
            with TemporaryDirectory(prefix="document-signing-") as directory:
                path = Path(directory) / "signed.pdf"
                if policy.provider == "pkcs12":
                    if profile.get("identity", "organization") == "individual" and profile.get("user_id") != user.pk:
                        raise PermissionDenied("This certificate belongs to a different signer.")
                    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
                    from pyhanko.sign import signers
                    try:
                        signed = signers.sign_pdf(IncrementalPdfFileWriter(BytesIO(original)),
                            signature_meta=signers.PdfSignatureMetadata(field_name=f"ERP_{item.pk.hex}", reason=item.reason),
                            signer=load_signer(profile)).getvalue()
                    except ValidationError:
                        raise
                    except Exception:
                        raise ValidationError("Signing could not finish. No signed version was saved.") from None
                elif upload:
                    signed = upload.read(MAX_BYTES + 1)
                else:
                    raise ValidationError("Return the original PDF with your certificate-based signature added.")
                check_pdf(signed)
                # Signatures must be incremental additions, never a substitute PDF.
                if not signed.startswith(original) or signed == original:
                    raise ValidationError("Return a signature added to the original PDF without rewriting its contents.")
                path.write_bytes(signed)
                scan_pdf(path)
                verification = verify_pdf_signature(path, trust_roots=trust_roots(profile))
                if verification.get("signature") != "verified":
                    raise ValidationError("The returned signature could not be verified against this organization's trusted certificates. No signed version was saved.")
                # Preserve the verified certificate identity, not a browser label.
                from pyhanko.pdf_utils.reader import PdfFileReader
                with path.open("rb") as stream:
                    signed_reader = PdfFileReader(stream)
                    original_reader = PdfFileReader(BytesIO(original))
                    signatures = signed_reader.embedded_signatures
                    if len(signatures) <= len(original_reader.embedded_signatures):
                        raise ValidationError("Add a new digital signature to the original PDF.")
                    from pyhanko.sign.diff_analysis import DEFAULT_DIFF_POLICY, DiffResult, ModificationLevel, StandardDiffPolicy
                    from pyhanko.sign.diff_analysis.form_rules_api import FormUpdatingRule
                    from pyhanko.sign.fields import FieldMDPSpec, FieldMDPAction
                    added_fields = [signature.field_name for signature in signatures[len(original_reader.embedded_signatures):]]
                    try:
                        base = signed_reader.get_historical_resolver(original_reader.xrefs.total_revisions - 1)
                        # pyHanko's form comparison expects dictionaries even
                        # before the first signature creates an AcroForm. Treat
                        # an absent form as an empty one for this comparison
                        # only; neither input nor signed bytes are rewritten.
                        if "/AcroForm" not in base.root:
                            from pyhanko.pdf_utils.generic import DictionaryObject, ArrayObject
                            base.root["/AcroForm"] = DictionaryObject({"/Fields": ArrayObject()})
                        # /SigFlags is an advisory bit mask set when the first
                        # signature is added. It is not document content.
                        flags = signed_reader.root["/AcroForm"].get("/SigFlags", 0)
                        if not isinstance(flags, int) or flags < 0 or flags > 3:
                            raise ValueError("Invalid signature flags")
                        comparison = StandardDiffPolicy(global_rules=DEFAULT_DIFF_POLICY.global_rules,
                            form_rule=FormUpdatingRule(DEFAULT_DIFF_POLICY.form_rule.field_rules,
                                ignored_acroform_keys=DEFAULT_DIFF_POLICY.form_rule.ignored_acroform_keys | {"/SigFlags"}))
                        changes = comparison.review_file(signed_reader,
                            base_revision=base,
                            field_mdp_spec=FieldMDPSpec(FieldMDPAction.EXCLUDE, fields=added_fields))
                    except Exception:
                        raise ValidationError("The returned PDF's changes could not be checked safely. Sign a freshly exported original and try again.") from None
                    if not isinstance(changes, DiffResult) or changes.modification_level > ModificationLevel.FORM_FILLING or not changes.changed_form_fields.issubset(set(added_fields)):
                        raise ValidationError("The returned PDF changes document content. Sign the original without changing its contents.")
                    certificate = signatures[-1].signer_cert
                    fingerprint = hashlib.sha256(certificate.dump()).hexdigest()
                    if policy.provider == "external" and profile.get("signer_certificates", {}).get(str(user.pk), "").lower() != fingerprint:
                        raise ValidationError("This signature does not match the certificate registered for the assigned signer.")
                    verification.update({"certificate_subject": certificate.subject.human_friendly,
                        "certificate_sha256": fingerprint,
                        "method": policy.provider, "identity": profile.get("identity", "organization"),
                        "checked_at": timezone.now().isoformat()})
                if document:
                    from SL_Records.services import add_version, event
                    version = add_version(document, SimpleUploadedFile("signed.pdf", signed, content_type="application/pdf"), user,
                        reason=f"Digitally signed: {item.reason}", is_signed=True)
                    item.signed_record_version = version.number
                    event(version.document, user, "digitally_signed", details={"signature_request": str(item.pk), "certificate_sha256": verification["certificate_sha256"]})
                item.signed_sha256 = hashlib.sha256(signed).hexdigest()
                item.signed_file.save("signed.pdf", ContentFile(signed), save=False)
                item.verification = verification
                item.status, item.signed_at = "signed", timezone.now()
        else:
            raise ValidationError("Choose a supported signature action.")
    item.response_note = reason[:1000]
    try:
        item.save()
        audit(item, user, item.status)
        if item.requested_by_id != user.pk:
            SystemNotification.objects.create(tenant=tenant, recipient=item.requested_by, category="workflow",
                title="Signature request updated", message=f"Your signature request is {item.status}.",
                route_path=f"/platform/signatures?request={item.pk}")
    except Exception:
        if action == "sign" and item.signed_file.name:
            item.signed_file.delete(save=False)
        raise
    return item
