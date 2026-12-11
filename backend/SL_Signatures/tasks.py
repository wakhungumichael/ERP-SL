"""Background invitations, expiry and durable webhook delivery.

Beat schedules sweep_signing_jobs; providers with remote APIs must also use jobs.
"""
import hashlib
import hmac
import ipaddress
import json
import socket
from datetime import timedelta
from urllib.parse import urlsplit

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail, get_connection
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.exceptions import PermissionDenied

from .models import SigningRequest, Signatory, WebhookDelivery, EvidencePackage, DocumentConversion
from .providers import decrypt
from .security import new_token, digest_token
from .services import TERMINAL, eligible, emit


def webhook_target(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        raise ValidationError("Choose a valid HTTPS webhook endpoint.") from None
    allowed = getattr(settings, "SIGNING_WEBHOOK_ALLOWED_HOSTS", [])
    if parsed.scheme != "https" or parsed.username or parsed.password or port not in (None, 443) or parsed.fragment or parsed.hostname not in allowed:
        raise ValidationError("Use an HTTPS webhook host approved in SIGNING_WEBHOOK_ALLOWED_HOSTS.")
    try:
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)})
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ValueError()
    except (OSError, ValueError):
        raise ValidationError("Webhook hosts must resolve to public addresses.") from None
    return parsed, addresses[0]


@shared_task(autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def invite_signatories(request_id, resend=False):
    from Platform_Core.models import SystemNotification
    with transaction.atomic():
        item = SigningRequest.objects.select_for_update().get(pk=request_id)
        if item.status not in ("pending_signature", "partially_signed") or item.expires_at <= timezone.now():
            return
        from .services import policy_for, entitlement
        try:
            policy_for(item.tenant, item.branch)
            entitlement(item.tenant)
        except (ValidationError, PermissionDenied):
            return
        if not item.tenant.is_active or item.tenant.status in ("suspended", "archived"):
            return
        frontend = settings.ERP_FRONTEND_URL.rstrip("/")
        for signer in item.signatories.filter(status="pending"):
            if not eligible(item, signer):
                continue
            if signer.user_id:
                SystemNotification.objects.get_or_create(tenant_id=item.tenant_id, recipient_id=signer.user_id,
                    category="workflow", route_path=f"/signing?request={item.id}",
                    defaults={"title": "Document awaiting your action", "message": "Review the document in Digital Signature."})
            elif not signer.token_hash or resend:
                if not frontend or (not settings.DEBUG and not frontend.startswith("https://")):
                    raise OSError("Configure an HTTPS signing frontend URL before inviting external signatories.")
                raw = new_token()
                signer.token_hash = digest_token(raw)
                signer.save(update_fields=["token_hash"])
                # Token stays out of task arguments, query strings, audit records and API responses.
                from .messaging import notification_policy, queue_sms
                channels = notification_policy(item.tenant, item.branch)
                text = f"Review and sign the document: {frontend}/signing/invite#token={raw}\nThis invitation expires at {item.expires_at.isoformat()}."
                if channels.email_enabled and channels.invite_by_email:
                    send_mail("Document awaiting your signature", text, settings.DEFAULT_FROM_EMAIL, [signer.email], fail_silently=False, connection=get_connection(timeout=15))
                if channels.sms_enabled and channels.invite_by_sms:
                    queue_sms(signer, text, "invitation", f"invite:{signer.pk}:{signer.token_hash[:20]}")
                if not ((channels.email_enabled and channels.invite_by_email) or (channels.sms_enabled and channels.invite_by_sms)):
                    raise ValidationError("An administrator must enable at least one invitation delivery channel.")
        emit(item, "signing.invitations.resent" if resend else "signing.invitations.sent")


@shared_task
def deliver_webhook(delivery_id):
    import urllib3
    # Lock across the bounded network call prevents simultaneous delivery workers.
    with transaction.atomic():
        delivery = WebhookDelivery.objects.select_for_update().select_related("webhook", "event").get(pk=delivery_id)
        if delivery.status in ("delivered", "exhausted") or delivery.next_attempt_at > timezone.now() or not delivery.webhook.active:
            return
        delivery.attempts += 1
        try:
            parsed, address = webhook_target(delivery.webhook.url)
            event = delivery.event
            payload = json.dumps({"id": str(event.pk), "type": event.event_type,
                "created_at": event.created_at.isoformat(), "request_id": str(event.request_id),
                "tenant_id": event.tenant_id, "branch_id": event.branch_id, "data": event.payload},
                sort_keys=True, separators=(",", ":"), default=str).encode()
            timestamp = str(int(timezone.now().timestamp()))
            secret = decrypt(delivery.webhook.secret_ciphertext)
            signature = hmac.new(secret.encode(), timestamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
            # Connect to the validated address; TLS validates the original hostname.
            pool = urllib3.HTTPSConnectionPool(address, port=443, server_hostname=parsed.hostname,
                assert_hostname=parsed.hostname, cert_reqs="CERT_REQUIRED", timeout=urllib3.Timeout(connect=5, read=10))
            try:
                response = pool.urlopen("POST", parsed.path + ("?" + parsed.query if parsed.query else ""),
                    body=payload, headers={"Host": parsed.hostname, "Content-Type": "application/json",
                        "X-Signing-Event": str(event.pk), "X-Signing-Signature": f"t={timestamp},v1={signature}"},
                    redirect=False, retries=False, preload_content=False)
                delivery.response_code = response.status
                delivery.status = "delivered" if 200 <= response.status < 300 else "pending"
                response.close()
            finally:
                pool.close()
        except Exception:
            # Provider response bodies, URLs, credentials and signed links never enter logs.
            delivery.status = "pending"
        if delivery.status != "delivered":
            delivery.status = "exhausted" if delivery.attempts >= 8 else "pending"
            delivery.next_attempt_at = timezone.now() + timedelta(seconds=min(3600, 30 * 2 ** delivery.attempts))
        delivery.save(update_fields=["attempts", "status", "next_attempt_at", "response_code"])


@shared_task
def sweep_signing_jobs():
    for item_id in SigningRequest.objects.filter(expires_at__lte=timezone.now()).exclude(status__in=TERMINAL).values_list("pk", flat=True)[:500]:
        with transaction.atomic():
            item = SigningRequest.objects.select_for_update().get(pk=item_id)
            if item.status not in TERMINAL and item.expires_at <= timezone.now():
                item.status = "expired"; item.save(update_fields=["status"])
                item.signatories.update(token_hash="")
                emit(item, "signing.request.expired")
    for delivery_id in WebhookDelivery.objects.filter(status="pending", webhook__active=True,
        next_attempt_at__lte=timezone.now()).values_list("pk", flat=True)[:500]:
        deliver_webhook.delay(str(delivery_id))
    for item in SigningRequest.objects.filter(status__in=["pending_signature", "partially_signed"],
        expires_at__gt=timezone.now()).select_related("tenant", "branch")[:500]:
        from .services import policy_for
        try:
            policy = policy_for(item.tenant, item.branch)
        except ValidationError:
            continue
        from Platform_Core.models import SystemNotification
        needs_invite = any(eligible(item, signer) and (
            (not signer.user_id and not signer.token_hash) or (signer.user_id and not SystemNotification.objects.filter(
                tenant_id=item.tenant_id, recipient_id=signer.user_id, route_path=f"/signing?request={item.id}").exists()))
            for signer in item.signatories.filter(status="pending"))
        if needs_invite:
            invite_signatories.delay(str(item.pk))
        if policy.reminder_days and (item.last_reminded_at or item.created_at) < timezone.now() - timedelta(days=policy.reminder_days):
            invite_signatories.delay(str(item.pk), resend=True)
            SigningRequest.objects.filter(pk=item.pk).update(last_reminded_at=timezone.now())
    for item_id in SigningRequest.objects.filter(status="completed", evidence_package__isnull=True).values_list("pk", flat=True)[:100]:
        build_evidence_package.delay(str(item_id))
    for job_id in DocumentConversion.objects.filter(status="pending").values_list("pk", flat=True)[:50]:
        convert_document.delay(str(job_id))
    from .models import MessageDelivery
    for delivery_id in MessageDelivery.objects.filter(status__in=["pending", "retry"],
        next_attempt_at__lte=timezone.now()).values_list("pk", flat=True)[:200]:
        deliver_message.delay(str(delivery_id))


@shared_task
def build_evidence_package(request_id):
    import zipfile
    from io import BytesIO
    from django.core.files.base import ContentFile
    from .services import checked_bytes, evidence_valid
    with transaction.atomic():
        item = SigningRequest.objects.select_for_update().get(pk=request_id)
        if item.status not in ("completed", "voided") or EvidencePackage.objects.filter(request=item).exists():
            return
        if not evidence_valid(item):
            raise ValueError("Evidence integrity check failed.")
        evidence = {"schema": "sl-signing-evidence-v1", "request_id": str(item.pk), "method": item.method,
            "assurance": item.assurance, "original_sha256": item.document_version.sha256,
            "signed_sha256": item.output_sha256, "events": list(item.events.values(
                "id", "sequence", "event_type", "actor", "payload", "previous_hash", "digest", "created_at")),
            "verification_references": list(item.verifications.values("reference", "result"))}
        evidence["certificates"] = list(item.certificates.values("signatory_id", "sha256", "subject", "issuer", "serial_number", "not_before", "not_after"))
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("original.pdf", checked_bytes(item.document_version.file, item.document_version.sha256))
            archive.writestr("signed.pdf", checked_bytes(item.output_file, item.output_sha256))
            archive.writestr("evidence.json", json.dumps(evidence, sort_keys=True, indent=2, default=str))
        body = stream.getvalue()
        package = EvidencePackage(request=item, tenant_id=item.tenant_id, branch_id=item.branch_id,
            sha256=hashlib.sha256(body).hexdigest())
        try:
            package.file.save("evidence.zip", ContentFile(body), save=False); package.save()
        except Exception:
            if package.file.name:
                package.file.delete(save=False)
            raise


@shared_task
def send_verification_code(signer_id):
    from .challenges import send_code
    send_code(signer_id)


@shared_task
def deliver_message(delivery_id):
    from .messaging import perform_delivery
    perform_delivery(delivery_id)


@shared_task
def convert_document(job_id):
    import subprocess
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from django.core.files.uploadedfile import SimpleUploadedFile
    from .services import upload_document, checked_bytes
    # Never hold an ERP transaction open during document conversion.
    changed = DocumentConversion.objects.filter(pk=job_id, status="pending").update(status="processing")
    if not changed:
        return
    job = DocumentConversion.objects.select_related("owner").get(pk=job_id)
    try:
        executable = getattr(settings, "SIGNING_LIBREOFFICE_PATH", "")
        if not executable or not Path(executable).is_file():
            raise ValidationError("An operator must configure SIGNING_LIBREOFFICE_PATH to convert DOCX documents.")
        from .security import context
        tenant, branch = context(job.owner)
        if tenant.pk != job.tenant_id or getattr(branch, "pk", None) != job.branch_id:
            raise ValidationError("Return to the upload's organization and branch before retrying conversion.")
        body = checked_bytes(job.source, job.source_sha256)
        with TemporaryDirectory(prefix="signing-docx-") as directory:
            path = Path(directory)
            (path / "document.docx").write_bytes(body)
            subprocess.run([executable, "--headless", "--nologo", "--nodefault", "--nolockcheck", "--norestore",
                f"-env:UserInstallation={(path / 'profile').as_uri()}", "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(path), str(path / "document.docx")],
                cwd=path, timeout=120, check=True, capture_output=True)
            output = path / "document.pdf"
            if not output.is_file() or output.stat().st_size > 50 * 1024 * 1024:
                raise ValidationError("Document conversion did not produce a PDF within the supported size.")
            version = upload_document(job.owner, SimpleUploadedFile("document.pdf", output.read_bytes(), content_type="application/pdf"), {"title": job.title})
        job.version, job.status, job.error = version, "completed", ""
    except ValidationError as exc:
        job.status, job.error = "failed", str(exc.detail)[:250]
    except Exception:
        job.status, job.error = "failed", "Document conversion failed. Export the document as PDF or ask an administrator to inspect the conversion service."
    job.save(update_fields=["version", "status", "error"])
