"""Shared signature requests, configuration and private file delivery."""
import hashlib
from io import BytesIO

from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from Platform_API.modules.mixins import tenant_or_403, has_active_permission
from Platform_Core.audit import log_business_event
from Platform_Core import digital_signatures as signing
from Platform_Core.models import DigitalSignatureRequest, DigitalSigningPolicy, OrganizationMembership
from django.conf import settings


class SigningAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def organization(self):
        tenant = tenant_or_403(self.request.user)
        if tenant is None:
            raise PermissionDenied("Select an organization first.")
        return tenant

    def user_access(self):
        user = self.request.user
        if not any(has_active_permission(user, f"Platform_Core.{action}_digital_signature") for action in ["request", "apply"]):
            raise PermissionDenied("Your selected role cannot access signature requests.")

    def item(self, pk):
        self.user_access()
        item = get_object_or_404(DigitalSignatureRequest.objects.select_related("tenant", "requested_by", "assigned_to").filter(
            Q(requested_by=self.request.user) | Q(assigned_to=self.request.user)), pk=pk, tenant=self.organization())
        signing.check_access(item, self.request.user, item.tenant)
        return item

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


def serialize(item, user):
    return {"id": str(item.pk), "title": item.title, "status": item.status, "reason": item.reason,
        "requested_by": item.requested_by_id, "requested_by_name": item.requested_by.get_full_name() or item.requested_by.username,
        "assigned_to": item.assigned_to_id, "assigned_to_name": item.assigned_to.get_full_name() or item.assigned_to.username,
        "source_module": item.source_module, "source_id": item.source_id, "source_version": item.source_version,
        "created_at": item.created_at.isoformat(), "signed_at": item.signed_at.isoformat() if item.signed_at else None,
        "signed_record_version": item.signed_record_version, "verification": item.verification,
        "response_note": item.response_note,
        "can_sign": item.status == "pending" and item.assigned_to_id == user.pk and has_active_permission(user, "Platform_Core.apply_digital_signature"),
        "can_cancel": item.status == "pending" and item.requested_by_id == user.pk}


class SignatureCapabilities(SigningAPIView):
    def get(self, request):
        tenant = self.organization()
        policy, profile, ready, message = signing.policy_status(tenant)
        can_request = has_active_permission(request.user, "Platform_Core.request_digital_signature")
        can_sign = has_active_permission(request.user, "Platform_Core.apply_digital_signature")
        signers = []
        if can_request:
            for member in OrganizationMembership.objects.filter(tenant=tenant, is_active=True, user__is_active=True).select_related("user"):
                user = member.user
                selected = tenant_or_403(user)
                if not selected or selected.pk != tenant.pk or not has_active_permission(user, "Platform_Core.apply_digital_signature"):
                    continue
                if policy.provider == "external" and str(user.pk) not in profile.get("signer_certificates", {}):
                    continue
                if policy.provider == "pkcs12" and profile.get("identity", "organization") == "individual" and profile.get("user_id") != user.pk:
                    continue
                signers.append({"id": user.pk, "name": user.get_full_name() or user.username})
        return Response({"enabled": policy.enabled, "ready": ready, "message": message, "provider": policy.provider,
            "identity": profile.get("identity", "organization"), "instructions": policy.instructions,
            "can_request": can_request, "can_sign": can_sign, "can_manage": has_active_permission(request.user, "Platform_Core.manage_digital_signatures"), "signers": signers})


class SigningPolicySerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    provider = serializers.ChoiceField(choices=["external", "pkcs12"])
    profile_key = serializers.CharField(max_length=80, allow_blank=True)
    instructions = serializers.CharField(max_length=1000, allow_blank=True)


class SignatureSettings(SigningAPIView):
    def require_manager(self, request):
        if not has_active_permission(request.user, "Platform_Core.manage_digital_signatures"):
            raise PermissionDenied("Your selected role cannot configure digital signatures.")

    def get(self, request):
        self.require_manager(request)
        tenant = self.organization()
        policy, _, ready, message = signing.policy_status(tenant)
        registry = getattr(settings, "DIGITAL_SIGNATURE_PROFILES", {})
        profiles = [{"key": key, "label": value.get("label", key), "identity": value.get("identity", "organization")}
            for key, value in registry.items() if isinstance(value, dict) and value.get("tenant_code") == tenant.code]
        return Response({"enabled": policy.enabled, "provider": policy.provider, "profile_key": policy.profile_key,
            "instructions": policy.instructions, "ready": ready, "message": message, "profiles": profiles})

    @transaction.atomic
    def put(self, request):
        self.require_manager(request)
        tenant = self.organization()
        serializer = SigningPolicySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        candidate = DigitalSigningPolicy(tenant=tenant, **values)
        if candidate.profile_key and not signing.profile_for(tenant, candidate):
            raise ValidationError({"profile_key": "Choose a certificate profile provisioned for this organization."})
        policy, _ = DigitalSigningPolicy.objects.update_or_create(tenant=tenant, defaults=values)
        log_business_event(event_group="system", event_type="digital_signature_configuration", tenant=tenant,
            actor=request.user, obj=policy, metadata={"enabled": policy.enabled, "provider": policy.provider, "profile_key": policy.profile_key})
        return self.get(request)


class SignatureRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    reason = serializers.CharField(max_length=1000)
    signer = serializers.IntegerField(min_value=1)
    record_id = serializers.IntegerField(min_value=1, required=False)
    expected_version = serializers.IntegerField(min_value=1, required=False)
    file = serializers.FileField(required=False, max_length=255)

    def validate(self, values):
        if bool(values.get("record_id")) == bool(values.get("file")):
            raise serializers.ValidationError("Choose a repository document or an uploaded PDF.")
        return values


class SignatureRequests(SigningAPIView):
    def get(self, request):
        self.user_access()
        tenant = self.organization()
        qs = DigitalSignatureRequest.objects.filter(tenant=tenant).filter(Q(requested_by=request.user) | Q(assigned_to=request.user)).select_related("tenant", "requested_by", "assigned_to")
        if request.query_params.get("record_id"):
            record_id = request.query_params["record_id"]
            if not record_id.isdecimal():
                raise ValidationError("Choose a valid repository document.")
            signing.record_source(request.user, tenant, record_id)
            qs = qs.filter(source_module="records", source_id=record_id)
        # Filter revoked document access before pagination or returning counts.
        from SL_ERP.product import includes_app
        from Platform_Core.platform import get_active_tenant_module_slugs
        if includes_app("SL_Records") and "records" in get_active_tenant_module_slugs(tenant):
            from SL_Records.access import visible_documents
            visible = [str(pk) for pk in visible_documents(request.user).filter(tenant=tenant).exclude(record_status="disposed").values_list("pk", flat=True)]
            qs = qs.exclude(Q(source_module="records") & ~Q(source_id__in=visible))
        else:
            qs = qs.exclude(source_module="records")
        pager = PageNumberPagination()
        pager.page_size = 25
        rows = pager.paginate_queryset(qs, request)
        return pager.get_paginated_response([serialize(item, request.user) for item in rows])

    def post(self, request):
        serializer = SignatureRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        item = signing.request_signature(user=request.user, tenant=self.organization(), signer_id=values["signer"],
            title=values["title"], reason=values["reason"], record_id=values.get("record_id"),
            expected_version=values.get("expected_version"), upload=values.get("file"))
        return Response(serialize(item, request.user), status=201)


class SignatureRequestDetail(SigningAPIView):
    def get(self, request, pk):
        return Response(serialize(self.item(pk), request.user))

    def post(self, request, pk):
        item = self.item(pk)
        serializer = SignatureActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        result = signing.finish_request(item_id=item.pk, tenant=item.tenant, user=request.user,
            action=values["action"], reason=values.get("reason", ""), upload=values.get("file"), confirmed=values.get("confirmed", False))
        return Response(serialize(result, request.user))


class SignatureActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["sign", "decline", "cancel"])
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    confirmed = serializers.BooleanField(required=False, default=False)
    file = serializers.FileField(required=False, max_length=255)


class SignatureFile(SigningAPIView):
    def get(self, request, pk, kind):
        item = self.item(pk)
        if kind not in {"original", "signed"} or kind == "signed" and item.status != "signed":
            raise ValidationError("This requested file is not available.")
        file = item.signed_file if kind == "signed" else item.original_file
        expected = item.signed_sha256 if kind == "signed" else item.source_sha256
        with file.open("rb") as source:
            body = source.read(signing.MAX_BYTES + 1)
        if hashlib.sha256(body).hexdigest() != expected:
            raise ValidationError("The file no longer matches its saved reference. Contact your administrator.")
        response = FileResponse(BytesIO(body), as_attachment=True, filename=f"{kind}-{item.pk}.pdf", content_type="application/pdf")
        response["X-Content-Type-Options"] = "nosniff"
        return response
