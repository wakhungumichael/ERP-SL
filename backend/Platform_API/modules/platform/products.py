"""SaaS-only product catalogue, release queue and annual licence controls."""
import hashlib
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, transaction
from django.db.utils import DatabaseError
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from Platform_Core.models import ProductDefinition, ProductEntitlement, ProductRelease, Tenant
from Platform_Core.product_releases import (archive_path, builder_ready, catalogue, composition,
    event, issue_entitlement, renew_entitlement)
from Platform_Core.product_licensing import certificate, public_key, signing_key


class SaaSAuthority(BasePermission):
    def has_permission(self, request, view):
        return (settings.SL_PRODUCT_PROFILE == "erp" and request.user.is_authenticated
                and request.user.is_superuser and settings.SL_PRODUCT_AUTHORITY_ENABLED)


class ProductAPIView(APIView):
    """Keep setup failures machine readable, including when Django DEBUG is on."""
    renderer_classes = [JSONRenderer]

    def handle_exception(self, exc):
        if isinstance(exc, DatabaseError):
            message = str(exc).lower()
            tables = (ProductDefinition._meta.db_table, ProductRelease._meta.db_table, ProductEntitlement._meta.db_table)
            missing_schema = any(table.lower() in message for table in tables) and any(
                marker in message for marker in ("no such table", "does not exist", "undefined table", "no such column", "unknown column")
            )
            if missing_schema:
                return Response({"code": "PRODUCT_SCHEMA_NOT_READY", "detail":
                    "Product administration setup is incomplete. An operator must apply the product database migrations and restart the backend."}, status=503)
            return Response({"code": "PRODUCT_DATABASE_UNAVAILABLE", "detail":
                "The product administration database is temporarily unavailable. Try again or contact the operator."}, status=503)
        return super().handle_exception(exc)


def validated(operation):
    try:
        return operation()
    except ModelValidationError as exc:
        raise ValidationError(exc.messages) from None


class DefinitionSerializer(serializers.ModelSerializer):
    resolved = serializers.SerializerMethodField()

    class Meta:
        model = ProductDefinition
        fields = ["id", "code", "name", "modules", "auto_issue", "renewal_mode", "validation_mode", "offline_grace_days", "resolved"]

    def get_resolved(self, obj):
        return composition(obj.modules)

    def validate_modules(self, value):
        validated(lambda: composition(value))
        return list(dict.fromkeys(value))

    def validate_offline_grace_days(self, value):
        if value > 30:
            raise ValidationError("Choose between 0 and 30 grace days.")
        return value

    def validate(self, attrs):
        if self.instance and "code" in attrs and attrs["code"] != self.instance.code:
            raise ValidationError("A product code is permanent. Create a separate product for a new code.")
        return attrs


class ReleaseSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    licence = serializers.SerializerMethodField()

    def get_licence(self, obj):
        entitlements = self.context.get("entitlements")
        entitlement = (entitlements.get(obj.deployment_id) if entitlements is not None else
            ProductEntitlement.objects.select_related("license").filter(deployment_id=obj.deployment_id).first())
        if not entitlement or entitlement.product_id != obj.product_id or entitlement.license.tenant_id != obj.tenant_id or set(entitlement.modules) != set(obj.modules):
            return None
        key = entitlement.license
        state = key.status
        if state == "active" and key.expiry_date and key.expiry_date <= timezone.now():
            state = "expired"
        return {"id": entitlement.pk, "status": state, "expiry_date": key.expiry_date}

    class Meta:
        model = ProductRelease
        fields = ["id", "uid", "product", "product_name", "version", "modules", "profile", "policy",
                  "tenant", "tenant_name", "deployment_id", "source_revision", "status", "failure",
                  "archive_sha256", "archive_bytes", "created_at", "finished_at", "licence", "release_notes", "published_at"]


class EntitlementSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name")
    tenant_name = serializers.CharField(source="license.tenant.name")
    expiry_date = serializers.DateTimeField(source="license.expiry_date")
    license_status = serializers.SerializerMethodField()
    reported_version = serializers.CharField(source="reported_release.version", read_only=True, allow_null=True)

    class Meta:
        model = ProductEntitlement
        fields = ["id", "product_name", "tenant_name", "deployment_id", "modules", "expiry_date", "license_status", "validation_mode", "renewal_mode", "revision", "reported_version", "last_update_check_at"]

    def get_license_status(self, obj):
        if obj.license.status == "active" and obj.license.expiry_date and obj.license.expiry_date <= timezone.now():
            return "expired"
        return obj.license.status


class ProductCatalog(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request):
        return Response({"modules": catalogue()["modules"], "builder": builder_ready(), "term": "annual"})

    def post(self, request):
        return Response(validated(lambda: composition(request.data.get("modules"))))


class ProductDefinitions(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request):
        return Response(DefinitionSerializer(ProductDefinition.objects.all(), many=True).data)

    def post(self, request):
        serializer = DefinitionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=201)


class ProductDefinitionDetail(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def patch(self, request, pk):
        serializer = DefinitionSerializer(get_object_or_404(ProductDefinition, pk=pk), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class BuildInput(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=ProductDefinition.objects.all())
    version = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$", max_length=80)
    tenant = serializers.PrimaryKeyRelatedField(queryset=Tenant.objects.filter(is_active=True, status="active"))
    deployment_id = serializers.UUIDField()
    release_notes = serializers.CharField(max_length=6000, required=False, allow_blank=True, default="")


class ProductReleases(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request):
        pager = PageNumberPagination()
        pager.page_size = 25
        rows = pager.paginate_queryset(ProductRelease.objects.select_related("product", "tenant"), request, view=self)
        entitlements = {item.deployment_id: item for item in ProductEntitlement.objects.select_related("license").filter(
            deployment_id__in=[row.deployment_id for row in rows])}
        return pager.get_paginated_response(ReleaseSerializer(rows, many=True, context={"entitlements": entitlements}).data)

    def post(self, request):
        serializer = BuildInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        product = data["product"]
        resolved = validated(lambda: composition(product.modules))
        if not resolved["ready"]:
            raise ValidationError(resolved["reason"])
        builder = builder_ready()
        if not builder["enabled"] or not builder["clean"] or not builder["revision"]:
            raise ValidationError("Enable a build runner on a clean, committed source checkout before queueing releases.")
        if product.auto_issue and not builder["signing_ready"]:
            raise ValidationError("Configure the licence signing key before enabling automatic issuance.")
        policy = {key: getattr(product, key) for key in ("auto_issue", "renewal_mode", "validation_mode", "offline_grace_days")}
        try:
            with transaction.atomic():
                release = ProductRelease.objects.create(**data, requested_by=request.user, modules=resolved["modules"],
                    profile=resolved["profile"], policy=policy, source_revision=builder["revision"])
        except IntegrityError:
            raise ValidationError("This product version already exists. Choose a new version.") from None
        return Response(ReleaseSerializer(release).data, status=202)


class ReleaseDownload(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request, pk):
        release = get_object_or_404(ProductRelease, pk=pk, status="succeeded")
        archive = validated(lambda: archive_path(release))
        try:
            handle = archive.open("rb")
        except OSError:
            raise ValidationError("Release archive is unavailable.") from None
        if hashlib.file_digest(handle, "sha256").hexdigest() != release.archive_sha256:
            handle.close()
            raise ValidationError("Release archive failed its integrity check.")
        handle.seek(0)
        return FileResponse(handle, as_attachment=True, filename=f"{release.product.code}-{release.version}.zip")


class ReleaseIssueLicense(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def post(self, request, pk):
        entitlement = validated(lambda: issue_entitlement(get_object_or_404(ProductRelease, pk=pk), request.user))
        return Response(EntitlementSerializer(entitlement).data)


class ProductEntitlements(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request):
        pager = PageNumberPagination()
        pager.page_size = 25
        rows = pager.paginate_queryset(ProductEntitlement.objects.select_related("product", "license__tenant", "reported_release").order_by("-created_at", "-pk"), request, view=self)
        return pager.get_paginated_response(EntitlementSerializer(rows, many=True).data)


class ProductEntitlementDetail(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def get(self, request, pk):
        entitlement = get_object_or_404(ProductEntitlement.objects.select_related("product", "license__tenant", "reported_release"), pk=pk)
        return Response(EntitlementSerializer(entitlement).data)


class EntitlementAction(ProductAPIView):
    permission_classes = [SaaSAuthority]

    def post(self, request, pk, action):
        if action == "renew":
            get_object_or_404(ProductEntitlement, pk=pk)
            data = RenewalInput(data=request.data)
            data.is_valid(raise_exception=True)
            entitlement = validated(lambda: renew_entitlement(pk, request.user, operation_id=data.validated_data["operation_id"]))
        else:
            with transaction.atomic():
                entitlement = get_object_or_404(ProductEntitlement.objects.select_for_update().select_related("license__tenant", "product", "release"), pk=pk)
                if action == "certificate":
                    response = Response({"certificate": validated(lambda: certificate(entitlement)),
                        "public_key": public_key(), "license_key": entitlement.license.license_key,
                        "validation_mode": entitlement.validation_mode,
                        "deployment_id": str(entitlement.deployment_id)})
                    response["Cache-Control"] = "no-store"
                    return response
                if action == "revoke":
                    entitlement.license.status = "revoked"
                    entitlement.license.save(update_fields=["status", "updated_at"])
                    entitlement.revision += 1
                    entitlement.save(update_fields=["revision", "updated_at"])
                    event(entitlement, "product_license_revoked", request.user)
                elif action == "policy":
                    data = PolicyInput(data=request.data)
                    data.is_valid(raise_exception=True)
                    entitlement.renewal_mode = data.validated_data["renewal_mode"]
                    entitlement.save(update_fields=["renewal_mode", "updated_at"])
                    event(entitlement, "product_license_policy_changed", request.user)
        return Response(EntitlementSerializer(entitlement).data)


class RenewalInput(serializers.Serializer):
    operation_id = serializers.UUIDField()


class PolicyInput(serializers.Serializer):
    renewal_mode = serializers.ChoiceField(choices=["manual", "automatic"])


class LicenseCheckThrottle(AnonRateThrottle):
    rate = "30/min"


class ProductLicenseCheck(ProductAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LicenseCheckThrottle]

    def post(self, request):
        header = request.headers.get("Authorization", "")
        if not settings.SL_PRODUCT_AUTHORITY_ENABLED or not header.startswith("ProductLicense ") or len(header) > 150:
            return Response({"detail": "Invalid product licence."}, status=403)
        try:
            deployment_id = uuid.UUID(str(request.data.get("deployment_id", "")))
        except ValueError:
            return Response({"detail": "Invalid product licence."}, status=403)
        entitlement = ProductEntitlement.objects.select_related("license__tenant", "license__subscription", "product", "release").filter(
            deployment_id=deployment_id, license__license_key=header[len("ProductLicense "):]).first()
        if not entitlement:
            return Response({"detail": "Invalid product licence."}, status=403)
        try:
            signing_key()
        except ModelValidationError:
            return Response({"detail": "The licence authority is temporarily unavailable."}, status=503)
        try:
            token = certificate(entitlement)
        except ModelValidationError:
            return Response({"detail": "Invalid product licence."}, status=403)
        response = Response({"certificate": token})
        response["Cache-Control"] = "no-store"
        return response
