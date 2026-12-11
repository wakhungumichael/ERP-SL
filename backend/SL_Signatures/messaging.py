"""Configurable SMS gateway transport. Secrets and message bodies never enter logs."""
import base64
import ipaddress
import json
import re
import socket
from datetime import timedelta
from urllib.parse import urlsplit, urlencode

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import NotificationPolicy, MessageDelivery, ProviderCredential, UsageRecord
from .providers import encrypt, decrypt, ProviderAdapter, ADAPTERS


def notification_policy(tenant, branch):
    policy = NotificationPolicy.objects.filter(tenant=tenant, branch=branch).first()
    if not policy and branch:
        policy = NotificationPolicy.objects.filter(tenant=tenant, branch__isnull=True).first()
    return policy or NotificationPolicy(tenant=tenant, branch=branch)


def validate_endpoint(url):
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password and parsed.port in (None, 443) and not parsed.fragment and not parsed.query
    except ValueError:
        valid = False
    if not valid:
        raise ValidationError("Use an HTTPS gateway endpoint without credentials or query parameters.")
    if parsed.hostname not in getattr(settings, "SIGNING_MESSAGING_ALLOWED_HOSTS", []):
        raise ValidationError("A platform operator must approve the gateway host in SIGNING_MESSAGING_ALLOWED_HOSTS.")
    try:
        addresses = sorted({row[4][0] for row in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)})
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ValueError()
    except (OSError, ValueError):
        raise ValidationError("Messaging gateways must resolve to public addresses.") from None
    return parsed, addresses[0]


class GenericHttpSmsAdapter(ProviderAdapter):
    capabilities = frozenset({"validate_configuration", "send_message", "get_transaction_cost"})

    def validate_configuration(self):
        validate_endpoint(self.config.api_base_url)
        if not ProviderCredential.objects.filter(configuration=self.config).exists():
            raise ValidationError("Save encrypted gateway credentials before enabling SMS.")
        return {"ready": True, "capabilities": sorted(self.capabilities), "note": "Settings validated. A test message is required to confirm gateway acceptance."}

    def send_message(self, recipient, message, idempotency_key):
        import urllib3
        self.validate_configuration()
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", recipient):
            raise ValidationError("Enter an international phone number, for example +254712345678.")
        parsed, address = validate_endpoint(self.config.api_base_url)
        credentials = decrypt(self.config.credential.ciphertext)
        headers = {"Host": parsed.hostname, "Accept": "application/json"}
        for name, value in credentials.get("headers", {}).items():
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,79}", name) or name.lower() in {"host", "content-length", "connection", "transfer-encoding", "content-type"} or "\r" in str(value) or "\n" in str(value):
                raise ValidationError("The gateway credential headers contain an unsupported header.")
            headers[name] = str(value)
        if self.config.auth_method == "bearer":
            headers["Authorization"] = "Bearer " + str(credentials.get("token", ""))
        elif self.config.auth_method == "basic":
            headers["Authorization"] = "Basic " + base64.b64encode((str(credentials.get("username", "")) + ":" + str(credentials.get("password", ""))).encode()).decode()
        payload = {**self.config.static_payload, **credentials.get("payload", {}),
            self.config.recipient_field: recipient, self.config.message_field: message}
        if self.config.sender_id:
            payload[self.config.sender_field] = self.config.sender_id
        if self.config.supports_idempotency:
            headers[self.config.idempotency_header] = idempotency_key
        body = json.dumps(payload).encode() if self.config.message_format == "json" else urlencode(payload).encode()
        headers["Content-Type"] = "application/json" if self.config.message_format == "json" else "application/x-www-form-urlencoded"
        pool = urllib3.HTTPSConnectionPool(address, server_hostname=parsed.hostname, assert_hostname=parsed.hostname,
            cert_reqs="CERT_REQUIRED", timeout=urllib3.Timeout(connect=5, read=15))
        try:
            response = pool.urlopen("POST", parsed.path or "/", body=body, headers=headers,
                redirect=False, retries=False, preload_content=False)
            status = response.status
            data = response.read(32769)
            response.close()
            if not 200 <= status < 300:
                return {"accepted": False, "status": status, "reference": ""}
            reference = ""
            if self.config.response_id_field and len(data) <= 32768:
                try:
                    result = json.loads(data)
                    for key in self.config.response_id_field.split("."):
                        result = result[key]
                    reference = str(result)[:200]
                except (ValueError, KeyError, TypeError):
                    pass
            return {"accepted": True, "status": status, "reference": reference}
        finally:
            pool.close()


ADAPTERS["generic_http_sms"] = GenericHttpSmsAdapter


def queue_sms(signer, message, purpose, key):
    policy = notification_policy(signer.tenant, signer.branch)
    if not policy.sms_enabled or not policy.sms_configuration:
        raise ValidationError("SMS is disabled or no SMS provider is configured.")
    config = policy.sms_configuration
    if config.tenant_id != signer.tenant_id or config.branch_id not in (None, signer.branch_id) or not config.active or not config.provider.active or config.adapter != "generic_http_sms":
        raise ValidationError("The selected SMS gateway is unavailable for this organization and branch.")
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", signer.phone):
        raise ValidationError("SMS delivery requires an international phone number for this participant.")
    delivery, created = MessageDelivery.objects.get_or_create(idempotency_key=key, defaults={
        "tenant_id": signer.tenant_id, "branch_id": signer.branch_id, "request": signer.request, "signatory": signer,
        "configuration": config, "purpose": purpose, "recipient_ciphertext": encrypt(signer.phone), "message_ciphertext": encrypt(message)})
    if created:
        from .tasks import deliver_message
        transaction.on_commit(lambda: deliver_message.delay(str(delivery.pk)), robust=True)
    return delivery


def perform_delivery(delivery_id):
    with transaction.atomic():
        delivery = MessageDelivery.objects.select_for_update().select_related("configuration__provider", "request", "signatory").get(pk=delivery_id)
        if delivery.status not in ("pending", "retry") or delivery.next_attempt_at > timezone.now():
            return
        config = delivery.configuration
        policy = notification_policy(delivery.tenant, delivery.branch)
        if not policy.sms_enabled or not config.active or not config.provider.active:
            delivery.status, delivery.error = "disabled", "SMS delivery was disabled by an administrator."
            delivery.save(update_fields=["status", "error"]); return
        if delivery.request_id:
            from .services import policy_for, entitlement
            from rest_framework.exceptions import PermissionDenied
            try:
                policy_for(delivery.tenant, delivery.branch)
                entitlement(delivery.tenant)
                if not delivery.tenant.is_active or delivery.tenant.status in ("suspended", "archived"):
                    raise PermissionDenied()
            except (ValidationError, PermissionDenied):
                delivery.status, delivery.error = "disabled", "Signing is disabled or the signing entitlement is inactive."
                delivery.save(update_fields=["status", "error"]); return
        if delivery.request and (delivery.request.status not in ("pending_signature", "partially_signed") or delivery.request.expires_at <= timezone.now()):
            delivery.status, delivery.error = "cancelled", "The signing request is no longer active."
            delivery.save(update_fields=["status", "error"]); return
        if delivery.signatory_id:
            signer = delivery.signatory
            stale_invite = delivery.purpose == "invitation" and (not signer.token_hash or not delivery.idempotency_key.endswith(signer.token_hash[:20]))
            stale_otp = delivery.purpose == "otp" and (not signer.challenge_expires_at or signer.challenge_expires_at <= timezone.now() or not signer.challenge_sent_at or not delivery.idempotency_key.endswith(str(signer.challenge_sent_at.timestamp())))
            if signer.status != "pending" or stale_invite or stale_otp:
                delivery.status, delivery.error, delivery.message_ciphertext = "cancelled", "This invitation or code has been used, replaced or expired.", ""
                delivery.save(update_fields=["status", "error", "message_ciphertext"]); return
        delivery.attempts += 1
        try:
            result = GenericHttpSmsAdapter(config).send_message(decrypt(delivery.recipient_ciphertext), decrypt(delivery.message_ciphertext), delivery.idempotency_key)
            delivery.response_code, delivery.provider_reference = result["status"], result["reference"]
            delivery.status = "accepted" if result["accepted"] else "failed"
            delivery.error = "" if result["accepted"] else "The SMS gateway did not accept the request."
            if result["accepted"] and delivery.request_id:
                UsageRecord.objects.get_or_create(tenant_id=delivery.tenant_id, branch_id=delivery.branch_id,
                    request=delivery.request, meter="sms_transaction", action_key=str(delivery.pk),
                    defaults={"unit_cost": config.transaction_cost, "currency": config.currency})
        except ValidationError:
            delivery.status, delivery.error = "failed", "The gateway configuration or recipient could not be validated."
        except Exception:
            # An ambiguous network outcome must not create duplicate SMS charges.
            delivery.status = "retry" if config.supports_idempotency and delivery.attempts < 5 else "unknown"
            delivery.error = "Gateway outcome is unknown. Reconcile with the provider before resending."
        if delivery.status == "failed" and delivery.response_code in (429, 500, 502, 503, 504) and config.supports_idempotency and delivery.attempts < 5:
            delivery.status = "retry"
        delivery.next_attempt_at = timezone.now() + timedelta(seconds=min(3600, 30 * 2 ** delivery.attempts))
        # Retain encrypted payload only while automatic retries are pending.
        if delivery.status not in ("retry", "pending"):
            delivery.message_ciphertext = ""
        delivery.save(update_fields=["attempts", "status", "provider_reference", "response_code", "error", "next_attempt_at", "message_ciphertext"])
