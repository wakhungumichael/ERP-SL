"""Ed25519 licence certificates: signing secrets stay on the SaaS authority."""
import base64
import json
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def signing_key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    try:
        value = settings.SL_LICENSE_SIGNING_KEY
        if not value and getattr(settings, "SL_LICENSE_SIGNING_KEY_FILE", ""):
            location = Path(settings.SL_LICENSE_SIGNING_KEY_FILE)
            if location.stat().st_size > 4096:
                raise ValueError()
            value = location.read_text(encoding="ascii").strip()
        return Ed25519PrivateKey.from_private_bytes(decode(value))
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        raise ValidationError("Configure a valid SaaS Ed25519 signing key.") from None


def public_key():
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return encode(signing_key().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))


def certificate(entitlement):
    from .platform import validate_license
    key = entitlement.license
    if not key.expiry_date or not validate_license(key, mark_validated=False)["valid"]:
        raise ValidationError("This licence is revoked, expired, or its organization is inactive.")
    now = timezone.now()
    valid_until = key.expiry_date
    if entitlement.validation_mode == "online":
        valid_until = min(valid_until, now + timedelta(days=1 + min(key.offline_grace_days, 30)))
    payload = {"contract": "sl.product.license/1", "deployment_id": str(entitlement.deployment_id),
        "product": entitlement.product.code, "profile": entitlement.release.profile,
        "modules": sorted(entitlement.modules), "revision": entitlement.revision,
        "organization_id": key.tenant_id, "seats": key.seats, "device_limit": key.device_limit,
        "validation_mode": entitlement.validation_mode, "issued_at": int(now.timestamp()),
        "expires_at": int(key.expiry_date.timestamp()), "valid_until": int(valid_until.timestamp())}
    body = encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    return body + "." + encode(signing_key().sign(body.encode("ascii")))


def verify_certificate(token, trusted_key=None):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        if not isinstance(token, str) or len(token) > 20000:
            raise ValueError()
        body, signature = token.split(".")
        Ed25519PublicKey.from_public_bytes(decode(trusted_key or settings.SL_LICENSE_PUBLIC_KEY)).verify(decode(signature), body.encode("ascii"))
        payload = json.loads(decode(body))
        now = int(timezone.now().timestamp())
        if payload["contract"] != "sl.product.license/1" or payload["issued_at"] > now + 300:
            raise ValueError()
        if now >= min(payload["valid_until"], payload["expires_at"]):
            raise ValueError()
        if str(uuid.UUID(settings.SL_DEPLOYMENT_ID)) != payload["deployment_id"]:
            raise ValueError()
        if payload["profile"] != settings.SL_PRODUCT_PROFILE or set(payload["modules"]) != set(settings.SL_PRODUCT_MODULES):
            raise ValueError()
        return payload
    except (ValueError, TypeError, KeyError, UnicodeError, InvalidSignature):
        raise ValidationError("A valid product licence for this deployment and module selection is required.") from None


def installed_certificate():
    try:
        location = Path(settings.SL_LICENSE_CERTIFICATE_FILE)
        if location.stat().st_size > 20000:
            raise ValueError()
        return verify_certificate(location.read_text(encoding="utf-8").strip())
    except (OSError, ValueError, AttributeError):
        raise ValidationError("Install or refresh this deployment's product licence.") from None


class ProductLicenseMiddleware:
    """Fail closed for licensed application requests, including private file downloads."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, "SL_PRODUCT_LICENSE_REQUIRED", False):
            # Keep health and the SaaS certificate endpoint reachable. The authority
            # endpoint authenticates with its own deployment-bound licence key.
            exempt = {"/api/healthz", "/api/healthz/", "/api/health/", "/health/", "/api/platform/product-license/check/",
                      "/api/platform/product-updates/check/", "/api/platform/product-updates/download/"}
            protected = request.path.startswith(("/api/", "/media/", "/admin/"))
            if protected and request.path not in exempt:
                try:
                    installed_certificate()
                except ValidationError as exc:
                    return JsonResponse({"code": "PRODUCT_LICENSE_REQUIRED", "detail": exc.messages[0]}, status=402)
        from .product_installation import maintenance_response
        maintenance = maintenance_response(request)
        return maintenance if maintenance is not None else self.get_response(request)
