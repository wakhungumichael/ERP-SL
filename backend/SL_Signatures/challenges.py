"""Email codes with expiry, attempt limits and one-use action proofs."""
import hmac
import secrets
from datetime import timedelta
from django.core.mail import send_mail, get_connection
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import ValidationError
from .models import Signatory, SigningRequest
from .security import new_token, digest_token
from .services import eligible, emit, policy_for, entitlement


def code_hash(signer_id, code):
    return salted_hmac("signing-email-challenge", f"{signer_id}:{code}", algorithm="sha256").hexdigest()


def send_code(signer_id):
    with transaction.atomic():
        request_id = Signatory.objects.values_list("request_id", flat=True).get(pk=signer_id)
        item = SigningRequest.objects.select_for_update().get(pk=request_id)
        policy_for(item.tenant, item.branch)
        entitlement(item.tenant)
        signer = Signatory.objects.select_for_update().select_related("request").get(pk=signer_id)
        now = timezone.now()
        if signer.status != "pending" or signer.request.status not in ("pending_signature", "partially_signed") or signer.request.expires_at <= now or not eligible(signer.request, signer):
            raise ValidationError("This participant is not ready to act.")
        if signer.challenge_sent_at and signer.challenge_sent_at > now - timedelta(minutes=1):
            raise ValidationError("Wait one minute before requesting another code.")
        code = f"{secrets.randbelow(1000000):06d}"
        signer.challenge_hash = code_hash(signer.pk, code)
        signer.challenge_expires_at = min(signer.request.expires_at, now + timedelta(minutes=10))
        signer.challenge_attempts, signer.proof_hash, signer.challenge_sent_at = 0, "", now
        signer.save(update_fields=["challenge_hash", "challenge_expires_at", "challenge_attempts", "proof_hash", "challenge_sent_at"])
        from .messaging import notification_policy, queue_sms
        policy = notification_policy(signer.tenant, signer.branch)
        text = f"Your document signing verification code is {code}. It expires in ten minutes. Do not share this code."
        channel = "email" if signer.request.method == "email_verification" else policy.otp_channel
        if channel == "sms":
            queue_sms(signer, text, "otp", f"otp:{signer.pk}:{now.timestamp()}")
        elif policy.email_enabled:
            send_mail("Your document signing verification code", text,
                settings.DEFAULT_FROM_EMAIL, [signer.email], fail_silently=False, connection=get_connection(timeout=15))
        else:
            raise ValidationError("The selected verification channel is disabled. Ask an administrator to enable email or SMS.")
        emit(item, "signing.authentication.challenge_sent", f"participant:{signer.pk}",
            signatory_id=str(signer.pk), channel=channel, expires_at=signer.challenge_expires_at.isoformat())


def verify_code(signer_id, code):
    error, proof = "", ""
    with transaction.atomic():
        request_id = Signatory.objects.values_list("request_id", flat=True).get(pk=signer_id)
        item = SigningRequest.objects.select_for_update().get(pk=request_id)
        signer = Signatory.objects.select_for_update().get(pk=signer_id)
        if not signer.challenge_hash or not signer.challenge_expires_at or signer.challenge_expires_at <= timezone.now() or signer.challenge_attempts >= 5:
            error = "This code is unavailable, expired or locked. Request a new code."
        else:
            signer.challenge_attempts += 1
            if not isinstance(code, str) or not hmac.compare_digest(signer.challenge_hash, code_hash(signer.pk, code)):
                error = "Incorrect verification code."
            else:
                proof = new_token(); signer.proof_hash = digest_token(proof); signer.challenge_hash = ""
            signer.save(update_fields=["challenge_attempts", "proof_hash", "challenge_hash"])
            emit(item, "signing.authentication.verified" if proof else "signing.authentication.failed",
                f"participant:{signer.pk}", signatory_id=str(signer.pk), attempt=signer.challenge_attempts)
    if error:
        raise ValidationError(error)
    return proof
