import hashlib
import requests

from django.core.exceptions import ValidationError
from django.http import FileResponse
from django.utils import timezone
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response

from Platform_Core.audit import log_business_event
from Platform_Core.models import ProductRelease
from Platform_Core.product_updates import (authority_entitlement, eligible_release, signed_notice,
    check_updates, update_status, approved_download, MAX_ARCHIVE_BYTES)
from Platform_Core.product_releases import archive_path
from .products import ProductAPIView, SaaSAuthority, LicenseCheckThrottle
from django.shortcuts import get_object_or_404


class InstallationAdmin(BasePermission):
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        from .views import _tenant_admin_profile
        return request.user.is_superuser or bool(_tenant_admin_profile(request.user))


class ReleasePublication(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def post(self, request, pk):
        release = get_object_or_404(ProductRelease, pk=pk, status="succeeded")
        publish = request.data.get("publish")
        if not isinstance(publish, bool):
            return Response({"detail": "Choose publish or withdraw."}, status=400)
        notes = request.data.get("release_notes", "")
        if publish:
            if not isinstance(notes, str) or not notes.strip() or len(notes) > 6000:
                return Response({"detail": "Enter release notes of 1 to 6000 characters, including migration and restart requirements."}, status=400)
            try:
                archive = archive_path(release)
                if not 0 < archive.stat().st_size <= MAX_ARCHIVE_BYTES or archive.stat().st_size != release.archive_bytes:
                    raise ValueError()
                with archive.open("rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != release.archive_sha256:
                        raise ValueError()
            except (OSError, ValueError, ValidationError):
                return Response({"detail": "The verified archive is unavailable or its integrity check failed."}, status=400)
            release.release_notes = notes.strip()
        release.published_at = timezone.now() if publish else None
        release.save(update_fields=["release_notes", "published_at", "updated_at"])
        log_business_event(event_group="product_distribution", event_type="product_update_published" if publish else "product_update_withdrawn",
            actor=request.user, tenant=release.tenant, obj=release,
            metadata={"release_id": str(release.uid), "version": release.version})
        return Response({"published_at": release.published_at})


class LicensedUpdateFeed(ProductAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LicenseCheckThrottle]
    download = False

    def post(self, request):
        try:
            entitlement = authority_entitlement(request.headers.get("Authorization", ""), request.data.get("deployment_id"))
        except ValidationError:
            return Response({"detail": "A valid deployment licence is required."}, status=403)
        try:
            release = eligible_release(entitlement, request.data.get("installed_release_id"),
                request.data.get("release_id") if self.download else None)
        except ValidationError as error:
            return Response({"detail": "; ".join(error.messages)}, status=400)
        if self.download:
            if not request.data.get("release_id") or not release:
                return Response({"detail": "This compatible published update is unavailable."}, status=404)
            try:
                handle = archive_path(release).open("rb")
            except (OSError, ValidationError):
                return Response({"detail": "The update archive is unavailable."}, status=503)
            if hashlib.file_digest(handle, "sha256").hexdigest() != release.archive_sha256:
                handle.close()
                return Response({"detail": "The update archive failed verification."}, status=503)
            handle.seek(0)
            response = FileResponse(handle, as_attachment=True, filename=f"{release.product.code}-{release.version}.zip")
        else:
            try:
                response = Response({"notice": signed_notice(release, entitlement) if release else None})
            except ValidationError:
                return Response({"detail": "Update signing is temporarily unavailable."}, status=503)
        response["Cache-Control"] = "no-store"
        if not self.download:
            # The baseline was validated for this authenticated entitlement.
            # This is a client report, not host-health or installation attestation.
            from Platform_Core.models import ProductEntitlement
            installed = ProductRelease.objects.get(uid=request.data["installed_release_id"])
            ProductEntitlement.objects.filter(pk=entitlement.pk).update(
                reported_release=installed, last_update_check_at=timezone.now())
        return response


class InstallationUpdates(ProductAPIView):
    permission_classes = [InstallationAdmin]

    def get(self, request):
        return Response(update_status())

    def post(self, request):
        check_updates()
        return Response(update_status())


class InstallationUpdateInstall(ProductAPIView):
    permission_classes = [InstallationAdmin]

    def post(self, request):
        from Platform_Core.product_installation import approve_installation
        try:
            installer = approve_installation(request.data.get('release_id'), request.user)
        except (ValidationError, OSError, requests.RequestException) as error:
            detail = '; '.join(error.messages) if isinstance(error, ValidationError) else 'The installation could not be queued. Refresh and try again.'
            return Response({'detail': detail}, status=400)
        from Platform_Core.models import ProductUpdateState
        log_business_event(event_group='product_updates', event_type='product_update_installation_approved',
                           actor=request.user, obj=ProductUpdateState.objects.get(pk=1), metadata={'release_id': request.data.get('release_id')})
        return Response(installer, status=202)

class InstallationUpdateDownload(ProductAPIView):
    permission_classes = [InstallationAdmin]

    def post(self, request):
        try:
            target, notice = approved_download(request.data.get("release_id"))
        except (ValidationError, OSError, requests.RequestException) as error:
            detail = "; ".join(error.messages) if isinstance(error, ValidationError) else "The update could not be downloaded. Try again."
            return Response({"detail": detail}, status=400)
        response = FileResponse(target, as_attachment=True, filename=f"product-update-{notice['version']}.zip")
        response["Cache-Control"] = "no-store"
        from Platform_Core.models import ProductUpdateState
        log_business_event(event_group="product_updates", event_type="product_update_download_approved", actor=request.user,
            obj=ProductUpdateState.objects.get(pk=1), metadata={"release_id": notice["release_id"], "version": notice["version"]})
        return response
