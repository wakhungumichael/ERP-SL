"""Published product updates: signed notices, periodic checks and approved downloads.

No HTTP request executes deployment commands or controls a Docker daemon.
"""
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time
import uuid
from urllib.parse import urlsplit

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import ProductEntitlement, ProductRelease, ProductUpdateState
from .product_licensing import decode, encode, signing_key
from .product_releases import archive_path

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024


def installation_info():
    location = Path(settings.BASE_DIR) / "SL_ERP/distribution.json"
    info = json.loads(location.read_text(encoding="utf-8")) if location.exists() else {}
    return {"profile": settings.SL_PRODUCT_PROFILE, "modules": sorted(settings.SL_PRODUCT_MODULES),
        "migration_family": info.get("migration_family", settings.SL_PRODUCT_PROFILE),
        "release": info.get("release"), "authority": settings.SL_PRODUCT_AUTHORITY_ENABLED}


def authority_entitlement(header, deployment_id):
    from .platform import validate_license
    if not settings.SL_PRODUCT_AUTHORITY_ENABLED or not header.startswith("ProductLicense ") or len(header) > 150:
        raise ValidationError("A valid deployment licence is required.")
    try:
        deployment_id = uuid.UUID(str(deployment_id))
    except (ValueError, TypeError):
        raise ValidationError("A valid deployment licence is required.") from None
    item = ProductEntitlement.objects.select_related("license__tenant", "license__subscription", "product", "release").filter(
        deployment_id=deployment_id, license__license_key=header[len("ProductLicense "):]).first()
    if not item or not validate_license(item.license, mark_validated=False)["valid"]:
        raise ValidationError("A valid deployment licence is required.")
    return item


def eligible_release(entitlement, installed_id, target_id=None):
    try:
        installed = ProductRelease.objects.get(uid=uuid.UUID(str(installed_id)), product=entitlement.product,
            profile=entitlement.release.profile, status="succeeded")
    except (ValueError, TypeError, ProductRelease.DoesNotExist):
        raise ValidationError("Install a release with recorded version metadata before using online updates.") from None
    if set(installed.modules) != set(entitlement.modules):
        raise ValidationError("The installed module selection does not match this licence.")
    candidates = ProductRelease.objects.filter(product=entitlement.product, profile=installed.profile,
        status="succeeded", published_at__isnull=False, pk__gt=installed.pk).order_by("-pk")
    if target_id:
        try:
            candidates = candidates.filter(uid=uuid.UUID(str(target_id)))
        except (ValueError, TypeError):
            raise ValidationError("The requested update is unavailable.") from None
    return next((row for row in candidates if set(row.modules) == set(entitlement.modules)), None)


def signed_notice(release, entitlement):
    payload = {"contract": "sl.product.update/1", "deployment_id": str(entitlement.deployment_id),
        "product": release.product.code, "profile": release.profile, "modules": sorted(release.modules),
        "release_id": str(release.uid), "version": release.version, "sequence": release.pk,
        "source_revision": release.source_revision, "sha256": release.archive_sha256,
        "bytes": release.archive_bytes, "notes": release.release_notes,
        "issued_at": int(time.time()), "expires_at": int(time.time()) + 86400}
    body = encode(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())
    return body + "." + encode(signing_key().sign(body.encode("ascii")))


def verify_notice(token):
    try:
        if not isinstance(token, str) or len(token) > 50000:
            raise ValueError()
        body, signature = token.split(".")
        Ed25519PublicKey.from_public_bytes(decode(settings.SL_LICENSE_PUBLIC_KEY)).verify(decode(signature), body.encode("ascii"))
        data = json.loads(decode(body))
        now = int(time.time())
        if data["contract"] != "sl.product.update/1" or data["issued_at"] > now + 300 or data["expires_at"] <= now:
            raise ValueError()
        if data["deployment_id"] != str(uuid.UUID(settings.SL_DEPLOYMENT_ID)) or data["profile"] != settings.SL_PRODUCT_PROFILE or set(data["modules"]) != set(settings.SL_PRODUCT_MODULES):
            raise ValueError()
        installed = installation_info().get("release") or {}
        if not installed.get("product_code") or data["product"] != installed["product_code"]:
            raise ValueError()
        uuid.UUID(data["release_id"])
        if not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]) or not 0 < data["bytes"] <= MAX_ARCHIVE_BYTES:
            raise ValueError()
        return data
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError, InvalidSignature):
        raise ValidationError("The update notice could not be verified for this installation.") from None


def authority_origin():
    origin = urlsplit(settings.SL_LICENSE_AUTHORITY_URL)
    if origin.scheme != "https" or not origin.hostname or origin.username or origin.password or origin.path not in {"", "/"} or origin.query or origin.fragment:
        raise ValidationError("Configure the trusted HTTPS SaaS authority origin before checking updates.")
    if not settings.SL_LICENSE_KEY or not settings.SL_LICENSE_PUBLIC_KEY:
        raise ValidationError("Configure this installation's licence key and trusted verification key.")
    return settings.SL_LICENSE_AUTHORITY_URL.rstrip("/")


def remote_request(path, extra=None):
    installed = installation_info().get("release")
    if not installed:
        raise ValidationError("This installation needs a manual versioned upgrade before online update checks are available.")
    return requests.post(authority_origin() + path,
        headers={"Authorization": "ProductLicense " + settings.SL_LICENSE_KEY},
        json={"deployment_id": settings.SL_DEPLOYMENT_ID, "installed_release_id": installed["id"], **(extra or {})},
        timeout=(5, 30), allow_redirects=False, stream=True)


def check_updates():
    state, _ = ProductUpdateState.objects.get_or_create(pk=1)
    try:
        with remote_request("/api/platform/product-updates/check/") as response:
            if response.status_code != 200:
                raise ValidationError("Update checks are unavailable. Check authority connectivity and the annual licence.")
            raw = response.raw.read(60001, decode_content=True)
            if len(raw) > 60000:
                raise ValidationError("The update response exceeded the allowed size.")
            token = json.loads(raw).get("notice")
            notice = verify_notice(token) if token else None
            state.available = {"notice": token, "release": notice} if notice else {}
            state.error = ""
    except (requests.RequestException, ValueError, KeyError, AttributeError, ValidationError) as error:
        state.error = "; ".join(error.messages)[:250] if isinstance(error, ValidationError) else "The update check could not reach or verify the authority. Try again later."
        # A stale offer cannot be approved when the authority is unavailable.
        state.available = {}
    state.checked_at = timezone.now()
    state.save()
    return state


def update_status():
    from .product_installation import agent_status
    info = installation_info()
    state, _ = ProductUpdateState.objects.get_or_create(pk=1)
    available = None
    if state.available:
        try:
            available = verify_notice(state.available["notice"])
            if (info.get("release") or {}).get("id") == available["release_id"]:
                available = None
        except (ValidationError, KeyError):
            pass
    return {"installation": info, "automatic_checks": settings.SL_PRODUCT_UPDATE_CHECKS,
        "configured": bool(settings.SL_LICENSE_AUTHORITY_URL and settings.SL_LICENSE_KEY and settings.SL_LICENSE_PUBLIC_KEY),
        "checked_at": state.checked_at, "error": state.error, "available": available,
        "approved_release": state.approved_release, "approved_at": state.approved_at,
        "installation_method": "admin_approved_local_agent", "installer": agent_status()}


def approved_download(release_id):
    state = check_updates()
    if state.error or not state.available:
        raise ValidationError(state.error or "No approved compatible update is available.")
    notice = verify_notice(state.available["notice"])
    if notice["release_id"] != str(release_id):
        raise ValidationError("The available update changed. Review its version and release notes before approving again.")
    target = tempfile.TemporaryFile()
    try:
        with remote_request("/api/platform/product-updates/download/", {"release_id": notice["release_id"]}) as response:
            if response.status_code != 200:
                raise ValidationError("The update was withdrawn, the licence is unavailable, or the package could not be downloaded.")
            digest, size = hashlib.sha256(), 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > notice["bytes"]:
                    raise ValidationError("The update package exceeded its signed size.")
                digest.update(chunk)
                target.write(chunk)
        if size != notice["bytes"] or digest.hexdigest() != notice["sha256"]:
            raise ValidationError("The update archive failed its signed integrity check.")
        target.seek(0)
        state.approved_release = uuid.UUID(notice["release_id"])
        state.approved_at = timezone.now()
        state.save(update_fields=["approved_release", "approved_at"])
        return target, notice
    except Exception:
        target.close()
        raise
