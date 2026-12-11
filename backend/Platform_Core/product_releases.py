"""Trusted-source release runner. HTTP handlers only queue fixed build requests."""
import hashlib
import json
import os
import subprocess
import shutil
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import LicenseKey, ProductDefinition, ProductEntitlement, ProductRelease


def catalogue():
    return json.loads((Path(settings.BASE_DIR) / "SL_ERP/products.json").read_text(encoding="utf-8"))


def composition(requested):
    catalog = catalogue()
    if not isinstance(requested, list) or not requested or any(not isinstance(x, str) for x in requested):
        raise ValidationError("Choose at least one module.")
    selected, visiting = [], set()

    def include(slug):
        if slug in visiting:
            raise ValidationError("Cyclic module dependencies.")
        if slug in selected:
            return
        if slug not in catalog["modules"]:
            raise ValidationError(f"Unknown module: {slug}.")
        visiting.add(slug)
        for dependency in catalog["modules"][slug]["requires"]:
            include(dependency)
        visiting.remove(slug)
        selected.append(slug)

    include("platform-core")
    for slug in requested:
        include(slug)
    profile = next((name for name, item in catalog["profiles"].items()
                    if name in {"erp", "edrms", "siem"} and set(item["modules"]) == set(selected)), None)
    return {"modules": selected, "profile": profile, "ready": bool(profile),
            "reason": "" if profile else "This combination needs an isolated migration family and packaging acceptance before it can be released."}


def build_source_root():
    """A private committed checkout may be separate from the mutable web workspace."""
    return Path(getattr(settings, "SL_PRODUCT_BUILD_ROOT", "") or Path(settings.BASE_DIR).parent).resolve()


def source_state():
    root = build_source_root()
    def git(*args):
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              check=True, timeout=15).stdout.strip()
    try:
        if Path(git("rev-parse", "--show-toplevel")).resolve() != root:
            return {"revision": "", "clean": False}
        revision = git("rev-parse", "HEAD")
        # Untracked source matters just as much as tracked modifications.
        clean = not git("status", "--porcelain", "--untracked-files=normal")
        return {"revision": revision, "clean": clean}
    except (OSError, subprocess.SubprocessError):
        return {"revision": "", "clean": False}


def signing_ready():
    from .product_licensing import signing_key
    try:
        signing_key()
        return True
    except ValidationError:
        return False


def builder_ready():
    state = source_state()
    return {**state, "enabled": bool(getattr(settings, "SL_PRODUCT_BUILDER_ENABLED", False)),
            "signing_ready": signing_ready()}


def archive_path(release):
    root = (Path(settings.BASE_DIR).parent / "output/products").resolve()
    candidate = root / f"release-{release.uid}.zip"
    if candidate.is_symlink() or candidate.resolve().parent != root:
        raise ValidationError("Unsafe release archive.")
    return candidate


def next_anniversary(value):
    try:
        return value.replace(year=value.year + 1)
    except ValueError:  # Leap day expires on February 28 next year.
        return value.replace(year=value.year + 1, day=28)


def existing_entitlement(release):
    existing = ProductEntitlement.objects.filter(deployment_id=release.deployment_id).select_related("license").first()
    if existing:
        if existing.product_id != release.product_id or existing.license.tenant_id != release.tenant_id or set(existing.modules) != set(release.modules):
            raise ValidationError("This deployment already has a different product, organization or module entitlement.")
        return existing  # Rebuilding/upgrading must not extend or reactivate a licence.


@transaction.atomic
def issue_entitlement(release, actor=None):
    release = ProductRelease.objects.select_for_update().get(pk=release.pk)
    if release.status != "succeeded":
        raise ValidationError("Only a verified release can be licensed.")
    if not signing_ready():
        raise ValidationError("Configure the SaaS licence signing key first.")
    if not release.tenant.is_active or release.tenant.status != "active":
        raise ValidationError("Activate the client organization before issuing its licence.")
    existing = existing_entitlement(release)
    if existing:
        return existing
    now = timezone.now()
    import secrets
    try:
        with transaction.atomic():
            key = LicenseKey.objects.create(tenant=release.tenant, license_key="SLP-" + secrets.token_hex(24),
                status="active", activation_date=now, expiry_date=next_anniversary(now),
                offline_grace_days=release.policy["offline_grace_days"], notes=f"Annual product licence: {release.product.code}")
            entitlement = ProductEntitlement.objects.create(license=key, release=release, product=release.product,
                deployment_id=release.deployment_id, modules=release.modules,
                validation_mode=release.policy["validation_mode"], renewal_mode=release.policy["renewal_mode"])
    except IntegrityError:
        existing = existing_entitlement(release)
        if existing:
            return existing
        raise ValidationError("Licence issuance conflicted with another operation. Retry issuance.") from None
    event(entitlement, "product_license_issued", actor)
    return entitlement


def event(entitlement, kind, actor=None):
    from .audit import log_business_event
    log_business_event(event_group="product_licensing", event_type=kind, actor=actor,
        tenant=entitlement.license.tenant, obj=entitlement,
        metadata={"deployment_id": str(entitlement.deployment_id), "revision": entitlement.revision})


@transaction.atomic
def renew_entitlement(pk, actor=None, automatic=False, operation_id=None):
    entitlement = ProductEntitlement.objects.select_for_update().select_related("license__tenant").get(pk=pk)
    key = LicenseKey.objects.select_for_update().get(pk=entitlement.license_id)
    if operation_id and str(operation_id) in entitlement.renewal_operations:
        return entitlement
    if key.status == "revoked":
        raise ValidationError("Revoked licences cannot be renewed.")
    if automatic and entitlement.renewal_mode != "automatic":
        return entitlement
    now = timezone.now()
    if automatic and key.expiry_date and key.expiry_date > now:
        return entitlement
    if not key.tenant.is_active or key.tenant.status != "active":
        raise ValidationError("Activate the organization before renewing its licence.")
    key.expiry_date = next_anniversary(max(now, key.expiry_date or now))
    key.status = "active"
    key.save(update_fields=["expiry_date", "status", "updated_at"])
    entitlement.revision += 1
    if operation_id:
        entitlement.renewal_operations = [*entitlement.renewal_operations, str(operation_id)]
    entitlement.save(update_fields=["revision", "renewal_operations", "updated_at"])
    entitlement.license = key
    event(entitlement, "product_license_renewed", actor)
    return entitlement


def process_release(pk):
    """Exactly one runner claims a job; failed or abandoned jobs need a new version."""
    if not getattr(settings, "SL_PRODUCT_BUILDER_ENABLED", False):
        raise ValidationError("The product builder is disabled on this server.")
    with transaction.atomic():
        release = ProductRelease.objects.select_for_update().get(pk=pk)
        if release.status != "queued":
            return release
        release.status = "building"
        release.save(update_fields=["status", "updated_at"])
    try:
        state = source_state()
        if not state["clean"] or state["revision"] != release.source_revision:
            raise ValidationError("Build source must be a clean checkout of the requested revision.")
        resolved = composition(release.modules)
        if not resolved["ready"] or resolved["profile"] != release.profile:
            raise ValidationError("The selected module combination is not approved for packaging.")
        root = build_source_root()
        archive = archive_path(release)
        # The verifier requires exports beneath its own source checkout. Publish
        # only the verified ZIP to the authority's authenticated artifact store.
        build_archive = root / "output/products" / archive.name
        output = build_archive.with_suffix("")
        log_root = Path(settings.BASE_DIR).parent / "output/product-build-logs"
        log_root.mkdir(parents=True, exist_ok=True)
        # Do not pass the SaaS DB, signing key, SMTP credentials, etc. into QA builds.
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMSPEC", "PATHEXT", "PRODUCT_PYTHON"}
        environment = {key: value for key, value in os.environ.items() if key.upper() in allowed}
        environment["SL_PRODUCT_LICENSE_REQUIRED"] = "false"
        with (log_root / f"{release.uid}.log").open("x", encoding="utf-8") as log:
            run = subprocess.run([getattr(settings, "SL_PRODUCT_NODE", "node"), str(root / "scripts/package-product.mjs"),
                "--profile", release.profile, "--output", str(output), "--release-id", str(release.uid),
                "--version", release.version, "--source-revision", release.source_revision,
                "--product-code", release.product.code], cwd=root, env=environment,
                stdout=log, stderr=subprocess.STDOUT, timeout=3600, check=False)
        if run.returncode:
            raise ValidationError("Packaging verification failed. An operator can inspect the private build log.")
        if source_state() != state:
            raise ValidationError("Source changed during the build; this release cannot be downloaded.")
        if build_archive.is_symlink() or build_archive.resolve().parent != (root / "output/products").resolve():
            raise ValidationError("Unsafe build archive.")
        if build_archive != archive:
            archive.parent.mkdir(parents=True, exist_ok=True)
            with build_archive.open("rb") as source, archive.open("xb") as destination:
                shutil.copyfileobj(source, destination)
        with archive.open("rb") as handle:
            release.archive_sha256 = hashlib.file_digest(handle, "sha256").hexdigest()
        release.archive_bytes = archive.stat().st_size
        release.status = "succeeded"
    except (ValidationError, OSError, subprocess.SubprocessError) as exc:
        release.status = "failed"
        release.failure = "; ".join(exc.messages)[:250] if isinstance(exc, ValidationError) else "Build runner failed. Inspect the private operator log."
    release.finished_at = timezone.now()
    release.save()
    if release.status == "succeeded" and release.policy.get("auto_issue"):
        try:
            issue_entitlement(release, release.requested_by)
        except ValidationError:
            release.failure = "Package verified; automatic licensing needs attention. Use Issue licence after correcting configuration."
            release.save(update_fields=["failure", "updated_at"])
    return release
