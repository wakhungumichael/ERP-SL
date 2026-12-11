"""Transactional signing engine. No imports from ERP business modules."""
import hashlib
import hmac
import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import PermissionDenied, ValidationError

from Platform_Core.models import OrganizationMembership
from .models import (Document, DocumentVersion, SigningRequest, Signatory, SignatureField, SigningPolicy,
    SignatureProfile, SigningEvent, Verification, Subscription, UsageRecord, Webhook, WebhookDelivery, Workflow, Certificate)
from .providers import adapter_for
from .security import context, scope

TERMINAL = {"completed", "declined", "rejected", "expired", "cancelled", "failed", "voided"}


def policy_for(tenant, branch):
    policy = SigningPolicy.objects.filter(tenant=tenant, branch=branch).first()
    if not policy and branch:
        policy = SigningPolicy.objects.filter(tenant=tenant, branch__isnull=True).first()
    if not policy or not policy.enabled:
        raise ValidationError("Digital Signature is disabled for this organization or branch.")
    return policy


def entitlement(tenant, *, lock=False):
    if lock:
        type(tenant).objects.select_for_update().get(pk=tenant.pk)
    now = timezone.now()
    qs = Subscription.objects.select_related("package").filter(tenant=tenant, active=True,
        package__active=True, starts_at__lte=now, ends_at__gt=now).order_by("-ends_at")
    subscription = (qs.select_for_update() if lock else qs).first()
    if subscription:
        return subscription
    from Platform_Core.platform import get_active_tenant_module_slugs
    if "digital-signatures" not in get_active_tenant_module_slugs(tenant):
        raise PermissionDenied("Activate the Digital Signature ERP module or a standalone signing subscription.")
    return None


def event_digest(event):
    value = json.dumps({"id": str(event.id), "request": str(event.request_id),
        "tenant": event.tenant_id, "branch": event.branch_id, "sequence": event.sequence,
        "type": event.event_type, "actor": event.actor, "payload": event.payload,
        "created_at": event.created_at.isoformat(), "previous": event.previous_hash}, sort_keys=True, separators=(",", ":"), default=str)
    return salted_hmac("sl-signing-evidence-v1", value, algorithm="sha256").hexdigest()


def emit(request, event_type, actor="", **payload):
    # All callers hold the parent request row lock (or have just inserted it).
    previous = request.events.order_by("-sequence").first()
    event = SigningEvent(request=request, tenant_id=request.tenant_id, branch_id=request.branch_id,
        sequence=previous.sequence + 1 if previous else 1, event_type=event_type, actor=str(actor), payload=payload,
        previous_hash=previous.digest if previous else "")
    event.digest = event_digest(event)
    event.save()
    for webhook in Webhook.objects.filter(tenant_id=request.tenant_id, branch_id=request.branch_id, active=True):
        WebhookDelivery.objects.get_or_create(webhook=webhook, event=event,
            defaults={"tenant_id": request.tenant_id, "branch_id": request.branch_id})
    return event


def evidence_valid(request):
    previous, sequence = "", 1
    for event in request.events.all():
        if event.sequence != sequence or event.previous_hash != previous or not hmac.compare_digest(event.digest, event_digest(event)):
            return False
        previous, sequence = event.digest, sequence + 1
    return sequence > 1


def checked_bytes(file, expected):
    with file.open("rb") as stream:
        body = stream.read()
    if not hmac.compare_digest(hashlib.sha256(body).hexdigest(), expected):
        raise ValidationError("The stored document no longer matches its recorded hash.")
    return body


def inspect_pdf(body):
    from pypdf import PdfReader
    if not body.startswith(b"%PDF-"):
        raise ValidationError("Upload a PDF document. Convert other formats before signing.")
    try:
        reader = PdfReader(BytesIO(body), strict=True)
        if reader.is_encrypted or not 0 < len(reader.pages) <= 1000:
            raise ValueError()
        # Scripted and embedded content requires sanitization outside the signing service.
        root = reader.trailer["/Root"]
        names = root.get("/Names", {})
        if hasattr(names, "get_object"):
            names = names.get_object()
        if any(key in root for key in ["/OpenAction", "/AA"]) or any(key in names for key in ["/EmbeddedFiles", "/JavaScript"]):
            raise ValueError()
        for page in reader.pages:
            if "/AA" in page:
                raise ValueError()
            for reference in page.get("/Annots", []):
                annotation = reference.get_object()
                if any(key in annotation for key in ("/AA", "/RichMediaContent", "/FS")):
                    raise ValueError()
                action = annotation.get("/A")
                if action and action.get_object().get("/S") not in ("/URI", "/GoTo"):
                    raise ValueError()
        return len(reader.pages)
    except Exception:
        raise ValidationError("Choose an unencrypted PDF with no active or embedded content.") from None


def scan(body):
    from Platform_Core.digital_signatures import scan_pdf
    with TemporaryDirectory(prefix="signing-scan-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(body)
        scan_pdf(path)


def upload_document(user, upload, values, *, document=None):
    tenant, branch = context(user)
    policy = policy_for(tenant, branch)
    subscription = entitlement(tenant)
    maximum = min(policy.max_document_bytes, subscription.package.max_document_bytes if subscription else policy.max_document_bytes)
    body = upload.read(maximum + 1)
    if not body or len(body) > maximum:
        raise ValidationError("The document exceeds this organization's configured size limit.")
    pages = inspect_pdf(body)
    scan(body)
    with transaction.atomic():
        if document:
            document = scope(Document.objects.select_for_update(), user).get(pk=document.pk, owner=user)
            number = (document.versions.order_by("-number").values_list("number", flat=True).first() or 0) + 1
        else:
            document = Document.objects.create(tenant=tenant, branch=branch, owner=user, **values)
            number = 1
        version = DocumentVersion(document=document, tenant=tenant, branch=branch, number=number,
            sha256=hashlib.sha256(body).hexdigest(), byte_size=len(body), page_count=pages)
        try:
            version.file.save("original.pdf", ContentFile(body), save=False)
            version.save()
        except Exception:
            if version.file.name:
                version.file.delete(save=False)
            raise
    return version


@transaction.atomic
def create_request(user, values, idempotency_key=None):
    tenant, branch = context(user)
    type(tenant).objects.select_for_update().get(pk=tenant.pk)
    payload_hash = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    policy = policy_for(tenant, branch)
    entitlement(tenant, lock=True)
    if idempotency_key:
        previous = SigningRequest.objects.filter(tenant=tenant, idempotency_key=idempotency_key).first()
        if previous:
            if previous.requested_by_id != user.pk or previous.branch_id != getattr(branch, "pk", None):
                raise ValidationError("This idempotency key is already in use.")
            if previous.payload_sha256 != payload_hash:
                raise ValidationError("This idempotency key belongs to a different request payload.")
            return previous, False
    version = scope(DocumentVersion.objects.select_related("document"), user).filter(pk=values["document_version_id"], document__owner=user).first()
    if not version:
        raise ValidationError("Select a document version owned by you in this branch.")
    profile = None
    method, assurance, provider_config = values["method"], "electronic_acceptance", None
    if values.get("profile_id"):
        profile = scope(SignatureProfile.objects.all(), user, shared=True).filter(pk=values["profile_id"], active=True).first()
        if not profile:
            raise ValidationError("Choose an active signature profile for this organization and branch.")
        method, assurance, provider_config = profile.method, profile.minimum_assurance, profile.provider_config
    elif values["method"] == "certificate_based":
        raise ValidationError("Certificate signing requires an approved signature profile.")
    if method not in policy.permitted_methods or (assurance == "certificate_based" and method != "certificate_based"):
        raise ValidationError("The selected method does not satisfy the configured signature policy.")
    # Category minima cannot be bypassed by omitting the profile on the API.
    minima = scope(SignatureProfile.objects.all(), user, shared=True).filter(active=True,
        document_category=version.document.category, minimum_assurance="certificate_based")
    if version.document.category and minima.exists() and method != "certificate_based":
        raise ValidationError("This document category requires certificate-based signing.")
    if method == "certificate_based":
        assurance = "certificate_based"
        validate_provider(provider_config, tenant, branch, policy)
    workflow = None
    participants, fields = values["signatories"], values.get("fields", [])
    if values.get("workflow_id"):
        workflow = scope(Workflow.objects.all(), user, shared=True).filter(pk=values["workflow_id"], active=True).first()
        if not workflow:
            raise ValidationError("Choose an active signing workflow for this branch.")
        steps = [step for step in workflow.steps.all() if not step.category_condition or step.category_condition == version.document.category]
        expected = sorted((step.role, step.kind, step.order) for step in steps)
        actual = sorted((p.get("role", ""), p["kind"], p["order"]) for p in participants)
        if not steps or actual != expected:
            raise ValidationError("Assign exactly one participant to each applicable workflow step, preserving its role, action and order.")
        values["mode"] = workflow.mode
    if not any(p["kind"] != "approver" for p in participants):
        raise ValidationError("A signing request needs at least one signer or witness. Approval is a separate action.")
    seen = set()
    for participant in participants:
        key = (participant.get("user_id"), participant["email"].casefold())
        if key in seen:
            raise ValidationError("Add each participant once.")
        seen.add(key)
        if participant.get("user_id"):
            membership = OrganizationMembership.objects.filter(user_id=participant["user_id"], tenant=tenant, is_active=True, user__is_active=True).first()
            if not membership or membership.user.email.casefold() != participant["email"].casefold():
                raise ValidationError("The internal signer must have an active membership and matching email.")
            participant["name"] = membership.user.get_full_name() or membership.user.username
            if branch and membership.branch_id != branch.pk and not membership.branches.filter(pk=branch.pk).exists():
                raise ValidationError("The internal signer must have access to this branch.")
        elif not policy.allow_external:
            raise ValidationError("External signatories are disabled for this organization.")
        elif method == "certificate_based":
            raise ValidationError("External certificate signing needs an onboarded remote signing adapter.")
    for field in fields:
        if field["page"] > version.page_count:
            raise ValidationError("A field refers to a page outside this document.")
        if field["field_type"] == "seal":
            raise ValidationError("Organizational seals require a configured seal adapter.")
        if method == "certificate_based" and field["field_type"] not in ("signature", "witness"):
            raise ValidationError("The managed certificate adapter supports signature and witness placement. Use an electronic workflow for other field types.")
        signer = participants[field["signatory_index"]]
        if signer["kind"] == "approver" and field["field_type"] in ("signature", "witness"):
            raise ValidationError("Use an approval field for an approver. Approval must not be presented as a signature.")
    if method in ("drawn_signature", "uploaded_signature"):
        for index, participant in enumerate(participants):
            if participant["kind"] != "approver" and not any(field["signatory_index"] == index and field["field_type"] in ("signature", "witness") for field in fields):
                raise ValidationError("Place a signature or witness field for every participant who will provide a signature image.")
    now = timezone.now()
    expiry = values.get("expires_at", now + timedelta(days=policy.default_expiry_days))
    if expiry <= now or expiry > now + timedelta(days=365):
        raise ValidationError("Choose an expiry within the next year.")
    if values.get("due_at") and not now < values["due_at"] <= expiry:
        raise ValidationError("The due date must fall before the request expires.")
    item = SigningRequest.objects.create(tenant=tenant, branch=branch, requested_by=user, workflow=workflow,
        document_version=version, profile=profile, provider_config=provider_config, method=method, assurance=assurance,
        external_reference=values.get("external_reference", ""), idempotency_key=idempotency_key, payload_sha256=payload_hash,
        mode=values["mode"], expires_at=expiry, due_at=values.get("due_at"), reason=values.get("reason", ""))
    signatories = [Signatory.objects.create(tenant=tenant, branch=branch, request=item, **participant) for participant in participants]
    for field in fields:
        field = dict(field)
        signer = signatories[field.pop("signatory_index")]
        SignatureField.objects.create(request=item, tenant=tenant, branch=branch, signatory=signer, **field)
    emit(item, "signing.request.created", user.pk, original_sha256=version.sha256, method=method, assurance=assurance)
    return item, True


def validate_provider(config, tenant, branch, policy):
    if not config or config.tenant_id != tenant.pk or config.branch_id not in (None, getattr(branch, "pk", None)):
        raise ValidationError("Choose a provider configuration for this organization and branch.")
    if not policy.approved_providers.filter(pk=config.provider_id).exists():
        raise ValidationError("This provider is not approved by the organization's signing policy.")
    adapter = adapter_for(config)
    adapter.require("sign")
    adapter.validate_configuration()
    return adapter


def eligible(item, signer):
    if item.mode == "parallel":
        return True
    return not item.signatories.filter(status="pending", order__lt=signer.order).exists()


def reserve_usage(item, subscription):
    if item.usage.filter(meter="signing_request").exists():
        return
    cost, currency = 0, "KES"
    participants = list(item.signatories.exclude(kind="approver"))
    used = 0
    if subscription:
        package = subscription.package
        start = max(subscription.starts_at, timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        completed = set(UsageRecord.objects.filter(tenant_id=item.tenant_id, meter="signature_transaction", created_at__gte=start).values_list("action_key", flat=True))
        reserved = set(UsageRecord.objects.filter(tenant_id=item.tenant_id, meter="signature_reservation", created_at__gte=start,
            request__status__in=["pending_signature", "partially_signed"], request__expires_at__gt=timezone.now()).values_list("action_key", flat=True))
        used = len(completed | reserved)
        if package.included_transactions is not None and used + len(participants) > package.included_transactions and package.overage_charge is None:
            raise ValidationError("The subscription's signature transaction allowance has been used.")
        if package.included_documents is not None and not UsageRecord.objects.filter(tenant_id=item.tenant_id,
            meter="document", action_key=str(item.document_version_id)).exists() and UsageRecord.objects.filter(tenant_id=item.tenant_id,
            meter="document", created_at__gte=start).count() >= package.included_documents:
            raise ValidationError("The subscription's document allowance has been used.")
        if package.internal_user_limit is not None and OrganizationMembership.objects.filter(tenant_id=item.tenant_id, is_active=True).count() > package.internal_user_limit:
            raise ValidationError("The subscription's internal user limit has been exceeded.")
        if package.external_signatory_limit is not None and item.signatories.filter(user__isnull=True).count() > package.external_signatory_limit:
            raise ValidationError("This request exceeds the package's external signatory limit.")
        if item.method == "certificate_based" and not package.allow_certificates:
            raise ValidationError("This subscription does not include certificate-based signing.")
        currency = package.currency
    for index, signer in enumerate(participants):
        unit_cost = subscription.package.overage_charge if subscription and subscription.package.included_transactions is not None and used + index >= subscription.package.included_transactions else 0
        UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, branch_id=item.branch_id, request=item,
            meter="signature_reservation", action_key=str(signer.pk), defaults={"unit_cost": unit_cost or 0, "currency": currency})
    UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, branch_id=item.branch_id,
        request=item, meter="signing_request", action_key=str(item.pk), defaults={"unit_cost": cost, "currency": currency})
    UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, meter="document", action_key=str(item.document_version_id),
        defaults={"branch_id": item.branch_id, "request": item})


@transaction.atomic
def submit_request(item_id, user):
    item = scope(SigningRequest.objects.select_for_update(), user).get(pk=item_id)
    if item.requested_by_id != user.pk or item.status != "draft":
        raise ValidationError("Only the requester can submit a draft request.")
    policy = policy_for(item.tenant, item.branch)
    if item.method not in policy.permitted_methods or item.expires_at <= timezone.now():
        raise ValidationError("Review the signing policy and expiry before submitting.")
    subscription = entitlement(item.tenant, lock=True)
    from .messaging import notification_policy
    channels = notification_policy(item.tenant, item.branch)
    if item.signatories.filter(user__isnull=True).exists():
        if not ((channels.email_enabled and channels.invite_by_email) or (channels.sms_enabled and channels.invite_by_sms)):
            raise ValidationError("Enable an invitation channel before submitting a request with external participants.")
        if channels.sms_enabled and channels.invite_by_sms and item.signatories.filter(user__isnull=True, phone="").exists():
            raise ValidationError("Every external SMS recipient needs an international phone number.")
    if item.method == "email_verification" and not channels.email_enabled:
        raise ValidationError("Email verification requires the email channel to be enabled.")
    if policy.require_otp or item.method == "otp_verification":
        if channels.otp_channel == "sms" and (not channels.sms_enabled or item.signatories.filter(phone="").exists()):
            raise ValidationError("SMS verification requires an enabled SMS channel and a phone number for every participant.")
        if channels.otp_channel == "email" and not channels.email_enabled:
            raise ValidationError("Enable the email channel before requiring email verification.")
    reserve_usage(item, subscription)
    checked_bytes(item.document_version.file, item.document_version.sha256)
    if item.method == "certificate_based":
        validate_provider(item.provider_config, item.tenant, item.branch, policy)
    item.status = "pending_signature"
    item.save(update_fields=["status"])
    emit(item, "signing.request.sent", user.pk)
    from .tasks import invite_signatories
    transaction.on_commit(lambda: invite_signatories.delay(str(item.pk)), robust=True)
    return item


def fill_fields(item, signer, values):
    generated = {"signature": f"Accepted by {signer.name}", "full_name": signer.name,
        "witness": f"Witnessed by {signer.name}", "approval": f"Approved by {signer.name}",
        "date_signed": timezone.now().isoformat(), "designation": signer.designation,
        "initials": "".join(word[0] for word in signer.name.split())}
    for field in signer.fields.all():
        value = generated.get(field.field_type, str(values.get(str(field.pk), "")))
        if field.field_type == "designation" and not value:
            value = str(values.get(str(field.pk), ""))
        if field.required and not value.strip():
            raise ValidationError(f"Complete the required {field.field_type.replace('_', ' ')} field.")
        if field.field_type == "checkbox" and field.required and value not in ["true", "True", "on", "yes"]:
            raise ValidationError("Confirm every required checkbox.")
        field.value = value[:1000]
        field.save(update_fields=["value"])


def render_acceptance(item):
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
    original = checked_bytes(item.document_version.file, item.document_version.sha256)
    reader, writer = PdfReader(BytesIO(original)), PdfWriter()
    if any(field.get("/FT") == "/Sig" for field in (reader.get_fields() or {}).values()):
        raise ValidationError("This PDF contains certificate signatures. Use a certificate-based workflow to preserve them.")
    for index, page in enumerate(reader.pages, 1):
        page = writer.add_page(page)
        if page.rotation:
            page.transfer_rotation_to_content()
        fields = item.fields.filter(page=index)
        if fields.exists():
            overlay = BytesIO()
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            drawing = canvas.Canvas(overlay, pagesize=(width, height))
            for field in fields:
                drawing.setFont("Helvetica", max(5, min(10, height * field.height * 0.4)))
                if field.field_type in ("signature", "witness") and field.signatory.image:
                    from reportlab.lib.utils import ImageReader
                    with field.signatory.image.open("rb") as image:
                        drawing.drawImage(ImageReader(image), width * field.x, height * (1 - field.y - field.height),
                            width=width * field.width, height=height * field.height, preserveAspectRatio=True, mask="auto")
                else:
                    drawing.drawString(width * field.x, height * (1 - field.y - field.height / 2), field.value[:100])
            drawing.save()
            page.merge_page(PdfReader(overlay).pages[0])
    # A visible completion record accurately labels this as electronic acceptance.
    summary = BytesIO()
    drawing = canvas.Canvas(summary)
    drawing.setFont("Helvetica-Bold", 15)
    drawing.drawString(45, 790, "Electronic signing completion record")
    drawing.setFont("Helvetica", 9)
    for y, line in [(765, f"Request: {item.pk}"), (748, "Assurance: electronic acceptance"),
        (731, "Acceptance records do not certify a cryptographic PDF signature."),
        (714, f"Original SHA-256: {item.document_version.sha256}")]:
        drawing.drawString(45, y, line)
    y = 680
    for signer in item.signatories.all():
        if y < 60:
            drawing.showPage(); drawing.setFont("Helvetica", 9); y = 790
        drawing.drawString(45, y, f"{signer.kind.title()}: {signer.name[:70]} ({signer.status})")
        drawing.drawString(45, y - 14, f"Action recorded: {signer.acted_at.isoformat() if signer.acted_at else ''}")
        y -= 42
    drawing.save()
    for page in PdfReader(summary).pages:
        writer.add_page(page)
    output = BytesIO(); writer.write(output)
    return output.getvalue()


@transaction.atomic
def participant_action(item_id, signer_id, *, actor="", consent=False, action="sign", reason="", values=None, proof="", image=""):
    item = SigningRequest.objects.select_for_update().get(pk=item_id)
    signer = item.signatories.get(pk=signer_id)
    if item.status in TERMINAL or item.status == "draft":
        raise ValidationError("This signing request is closed or has not been submitted.")
    if item.expires_at <= timezone.now():
        raise ValidationError("This signing request has expired.")
    policy = policy_for(item.tenant, item.branch)
    entitlement(item.tenant, lock=True)
    if not signer.user_id and not policy.allow_external:
        raise ValidationError("External signing is currently disabled.")
    if item.method not in policy.permitted_methods:
        raise ValidationError("This signing method is no longer permitted.")
    if signer.status != "pending" or not eligible(item, signer):
        raise ValidationError("This participant has already acted or is waiting for an earlier signing step.")
    if action == "decline":
        if not reason.strip():
            raise ValidationError("Give a reason for declining.")
        signer.status = "rejected" if signer.kind == "approver" else "declined"
        item.status = signer.status
    elif action == "sign":
        if consent is not True:
            raise ValidationError("Review the PDF and explicitly authorize your action.")
        if policy.require_otp or item.method in ("email_verification", "otp_verification"):
            from .security import digest_token
            if not proof or not signer.proof_hash or not hmac.compare_digest(signer.proof_hash, digest_token(proof)) or not signer.challenge_expires_at or signer.challenge_expires_at <= timezone.now():
                raise ValidationError("Verify a current email code before signing.")
        if item.method in ("drawn_signature", "uploaded_signature") and signer.kind != "approver":
            save_signature_image(signer, image)
        checked_bytes(item.document_version.file, item.document_version.sha256)
        fill_fields(item, signer, values or {})
        if item.method == "certificate_based" and signer.kind != "approver":
            adapter = validate_provider(item.provider_config, item.tenant, item.branch, policy)
            body = checked_bytes(item.output_file, item.output_sha256) if item.output_file else checked_bytes(item.document_version.file, item.document_version.sha256)
            signed = adapter.sign(body, item, signer)
            with TemporaryDirectory(prefix="signing-verify-") as directory:
                path = Path(directory) / "signed.pdf"; path.write_bytes(signed)
                result = adapter.verify_signature(path)
            if result.get("signature") != "verified":
                raise ValidationError("Certificate verification did not succeed. No signature was accepted.")
            from pyhanko.pdf_utils.reader import PdfFileReader
            certificate = PdfFileReader(BytesIO(signed)).embedded_signatures[-1].signer_cert
            validity = certificate["tbs_certificate"]["validity"]
            Certificate.objects.create(tenant_id=item.tenant_id, branch_id=item.branch_id, request=item, signatory=signer,
                sha256=hashlib.sha256(certificate.dump()).hexdigest(), subject=certificate.subject.human_friendly,
                issuer=certificate.issuer.human_friendly, serial_number=str(certificate.serial_number),
                not_before=validity["not_before"].native, not_after=validity["not_after"].native)
            scan(signed)
            save_output(item, signed)
            UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, branch_id=item.branch_id,
                request=item, meter="provider_transaction", action_key=str(signer.pk), defaults={
                    "unit_cost": item.provider_config.transaction_cost, "currency": item.provider_config.currency})
        signer.status = "approved" if signer.kind == "approver" else "signed"
        item.status = "partially_signed" if signer.kind != "approver" or item.signatories.filter(status="signed").exists() else "pending_signature"
    else:
        raise ValidationError("Choose sign or decline.")
    signer.acted_at, signer.token_hash, signer.proof_hash = timezone.now(), "", ""
    signer.save(update_fields=["status", "acted_at", "token_hash", "proof_hash", "image"])
    emit(item, "signing.signatory.completed" if action == "sign" else f"signing.request.{item.status}", actor,
        signatory_id=str(signer.pk), kind=signer.kind, method=item.method,
        consent=consent is True, reason=reason[:1000], status=signer.status)
    if action == "sign":
        UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, branch_id=item.branch_id,
            request=item, meter="approval_action" if signer.kind == "approver" else "signatory_action", action_key=str(signer.pk))
        if signer.kind != "approver":
            reservation = item.usage.filter(meter="signature_reservation", action_key=str(signer.pk)).first()
            UsageRecord.objects.get_or_create(tenant_id=item.tenant_id, branch_id=item.branch_id, request=item,
                meter="signature_transaction", action_key=str(signer.pk), defaults={
                    "unit_cost": reservation.unit_cost if reservation else 0,
                    "currency": reservation.currency if reservation else "KES"})
        if not item.signatories.filter(status="pending").exists():
            if item.method != "certificate_based":
                save_output(item, render_acceptance(item))
            item.status, item.completed_at = "completed", timezone.now()
            Verification.objects.create(request=item, tenant_id=item.tenant_id, branch_id=item.branch_id,
                result="cryptographic_signature" if item.method == "certificate_based" else "electronic_acceptance",
                details={"original_sha256": item.document_version.sha256, "output_sha256": item.output_sha256,
                    "cryptographic": item.method == "certificate_based"})
            emit(item, "signing.request.completed", actor, output_sha256=item.output_sha256, assurance=item.assurance)
            from .tasks import build_evidence_package
            transaction.on_commit(lambda: build_evidence_package.delay(str(item.pk)), robust=True)
        else:
            if item.status == "partially_signed":
                emit(item, "signing.request.partially_signed", actor)
            from .tasks import invite_signatories
            transaction.on_commit(lambda: invite_signatories.delay(str(item.pk)), robust=True)
    item.save(update_fields=["status", "completed_at", "output_file", "output_sha256"])
    return item


def save_output(item, body):
    previous_name = item.output_file.name
    item.output_sha256 = hashlib.sha256(body).hexdigest()
    item.output_file.save("signed.pdf", ContentFile(body), save=False)
    # Preserve earlier signed revisions until the transaction commits.
    if previous_name:
        storage = item.output_file.storage
        transaction.on_commit(lambda: storage.delete(previous_name))


@transaction.atomic
def close_request(item_id, user, action, reason):
    item = scope(SigningRequest.objects.select_for_update(), user).get(pk=item_id)
    if item.requested_by_id != user.pk or not reason.strip():
        raise ValidationError("Only the requester can close a request, with a reason.")
    if action == "void" and item.status == "completed":
        item.status = "voided"
    elif action == "cancel" and item.status not in TERMINAL:
        item.status = "cancelled"
    else:
        raise ValidationError("This request cannot perform that transition.")
    item.save(update_fields=["status"])
    item.signatories.update(token_hash="")
    emit(item, f"signing.request.{item.status}", user.pk, reason=reason[:1000])
    return item


def save_signature_image(signer, encoded):
    import base64
    from PIL import Image
    if not isinstance(encoded, str) or not encoded.startswith("data:image/png;base64,") or len(encoded) > 1500000:
        raise ValidationError("Provide a PNG signature image of up to 1 MB.")
    try:
        body = base64.b64decode(encoded.split(",", 1)[1], validate=True)
        with Image.open(BytesIO(body)) as image:
            if image.format != "PNG" or image.width > 2000 or image.height > 1000 or image.width < 10 or image.height < 10:
                raise ValueError()
            image.load()
            clean = BytesIO(); image.convert("RGBA").save(clean, format="PNG")
    except Exception:
        raise ValidationError("Choose a valid signature PNG no larger than 2000 × 1000 pixels.") from None
    signer.image.save("signature.png", ContentFile(clean.getvalue()), save=False)


@transaction.atomic
def reassign(item_id, user, signer_id, target_user_id, reason, delegated=False):
    from .security import uuid_value
    item = scope(SigningRequest.objects.select_for_update(), user).get(pk=item_id)
    policy = policy_for(item.tenant, item.branch)
    if not policy.allow_delegation or item.status not in ("draft", "pending_signature", "partially_signed"):
        raise ValidationError("Reassignment and delegation are disabled or this request is closed.")
    signer = item.signatories.get(pk=uuid_value(signer_id))
    if signer.status != "pending" or (signer.user_id != user.pk if delegated else item.requested_by_id != user.pk):
        raise PermissionDenied("Only the requester can reassign or the assigned participant can delegate a pending step.")
    member = OrganizationMembership.objects.select_related("user").filter(user_id=target_user_id,
        tenant_id=item.tenant_id, is_active=True, user__is_active=True).first()
    if not member or not member.user.email or (item.branch_id and member.branch_id != item.branch_id and not member.branches.filter(pk=item.branch_id).exists()):
        raise ValidationError("Choose an active participant with email and access to this branch.")
    if not reason.strip():
        raise ValidationError("Give a reason for reassignment or delegation.")
    previous = signer.user_id
    signer.user, signer.name, signer.email = member.user, member.user.get_full_name() or member.user.username, member.user.email
    signer.token_hash = signer.challenge_hash = signer.proof_hash = ""
    signer.save(update_fields=["user", "name", "email", "token_hash", "challenge_hash", "proof_hash"])
    emit(item, "signing.signatory.delegated" if delegated else "signing.signatory.reassigned", user.pk,
        signatory_id=str(signer.pk), previous_user=previous, assigned_user=member.user_id, reason=reason[:1000])
    from .tasks import invite_signatories
    transaction.on_commit(lambda: invite_signatories.delay(str(item.pk)), robust=True)
    return item
