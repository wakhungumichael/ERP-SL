import hashlib
import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.authentication import TokenAuthentication, SessionAuthentication
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from Platform_API.modules.mixins import has_active_permission
from . import services
from .models import (Document, DocumentVersion, SigningRequest, Signatory, SignatureProfile, SigningPolicy,
    Provider, ProviderConfig, ProviderCredential, Package, Subscription, UsageRecord, ApiClient, Webhook, WebhookDelivery, Verification, Workflow, WorkflowStep, DocumentConversion, EvidencePackage, NotificationPolicy, MessageDelivery)
from .providers import adapter_for, encrypt
from .security import SigningClientAuthentication, context, scope, require, new_token, digest_token, uuid_value
from .serializers import RequestInput, ProviderSerializer, ConfigSerializer, ProfileSerializer, PolicySerializer, PackageSerializer


def serialized_request(item, detail=False):
    result = {"id": str(item.id), "title": item.document_version.document.title,
        "document_version_id": str(item.document_version_id), "status": item.status,
        "method": item.method, "assurance": item.assurance, "mode": item.mode,
        "requested_by": item.requested_by_id, "external_reference": item.external_reference,
        "expires_at": item.expires_at, "due_at": item.due_at, "created_at": item.created_at,
        "completed_at": item.completed_at, "original_sha256": item.document_version.sha256,
        "output_sha256": item.output_sha256, "reason": item.reason}
    policy = SigningPolicy.objects.filter(tenant_id=item.tenant_id, branch_id=item.branch_id).first()
    if not policy and item.branch_id:
        policy = SigningPolicy.objects.filter(tenant_id=item.tenant_id, branch__isnull=True).first()
    result["requires_otp"] = bool(policy and policy.require_otp) or item.method in ("email_verification", "otp_verification")
    result["allow_delegation"] = bool(policy and policy.allow_delegation)
    if detail:
        result["signatories"] = [{"id": str(s.id), "name": s.name, "email": s.email, "user_id": s.user_id,
            "kind": s.kind, "role": s.role, "order": s.order, "status": s.status,
            "eligible": services.eligible(item, s), "acted_at": s.acted_at} for s in item.signatories.all()]
        result["fields"] = list(item.fields.values("id", "signatory_id", "field_type", "page", "x", "y", "width", "height", "required", "value"))
        result["verifications"] = list(item.verifications.values("reference", "result", "created_at"))
    return result


class SigningView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [SigningClientAuthentication, TokenAuthentication, SessionAuthentication]
    class SigningRate(UserRateThrottle):
        rate = "120/min"
    throttle_classes = [SigningRate]

    def check(self, action):
        require(self.request.user, action, self.request.auth)
        if isinstance(self.request.auth, ApiClient):
            subscription = services.entitlement(self.request.auth.tenant)
            if subscription and not subscription.package.allow_api:
                raise PermissionDenied("The signing subscription does not include API access.")

    def requests(self):
        qs = scope(SigningRequest.objects.select_related("document_version__document"), self.request.user)
        if not has_active_permission(self.request.user, "SL_Signatures.signature_manage_workflows"):
            qs = qs.filter(Q(requested_by=self.request.user) | Q(signatories__user=self.request.user)).distinct()
        return qs

    def item(self, pk):
        return get_object_or_404(self.requests(), pk=pk)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class Overview(SigningView):
    def get(self, request):
        self.check("view")
        counts = {row["status"]: row["total"] for row in self.requests().values("status").annotate(total=Count("pk", distinct=True))}
        tenant, branch = context(request.user)
        policy = SigningPolicy.objects.filter(tenant=tenant, branch=branch).first()
        if not policy and branch:
            policy = SigningPolicy.objects.filter(tenant=tenant, branch__isnull=True).first()
        return Response({"counts": counts, "awaiting_me": self.requests().filter(signatories__user=request.user,
            signatories__status="pending", status__in=["pending_signature", "partially_signed"], expires_at__gt=timezone.now()).count(),
            "enabled": bool(policy and policy.enabled), "methods": policy.permitted_methods if policy else [],
            "allow_external": bool(policy and policy.allow_external), "user_id": request.user.pk,
            "permissions": [action for action in ["view", "create", "submit", "sign", "approve", "cancel", "verify", "download", "view_audit", "manage_settings", "manage_providers", "manage_workflows", "manage_subscriptions"]
                if has_active_permission(request.user, f"SL_Signatures.signature_{action}")],
            "platform_admin": request.user.is_superuser})


class Documents(SigningView):
    def get(self, request):
        self.check("view")
        return Response(list(scope(DocumentVersion.objects.select_related("document"), request.user).filter(document__owner=request.user)
            .order_by("-created_at").values("id", "document_id", "document__title", "number", "sha256", "page_count")[:200]))

    def post(self, request):
        self.check("create")
        upload = request.FILES.get("file")
        title = str(request.data.get("title", "")).strip()
        if not upload or not title or len(title) > 255:
            raise ValidationError("Upload a PDF and enter a title of up to 255 characters.")
        if upload.name.lower().endswith(".docx"):
            import zipfile
            from io import BytesIO
            from django.core.files.base import ContentFile
            tenant, branch = context(request.user)
            policy = services.policy_for(tenant, branch); services.entitlement(tenant)
            body = upload.read(policy.max_document_bytes + 1)
            if len(body) > policy.max_document_bytes:
                raise ValidationError("This document exceeds the configured size limit.")
            try:
                with zipfile.ZipFile(BytesIO(body)) as archive:
                    if "word/document.xml" not in archive.namelist() or sum(entry.file_size for entry in archive.infolist()) > 100 * 1024 * 1024 or len(archive.infolist()) > 2000:
                        raise ValueError()
                    if any("vbaproject" in name.lower() or name.lower().startswith("word/embeddings/") for name in archive.namelist()):
                        raise ValueError()
                    for name in archive.namelist():
                        if name.endswith(".rels") and b'TargetMode="External"' in archive.read(name):
                            raise ValueError()
            except Exception:
                raise ValidationError("Choose a DOCX without macros, embedded files or external links.") from None
            services.scan(body)
            job = DocumentConversion(tenant=tenant, branch=branch, owner=request.user, title=title,
                source_sha256=hashlib.sha256(body).hexdigest())
            job.source.save("original.docx", ContentFile(body), save=False); job.save()
            from .tasks import convert_document
            convert_document.delay(str(job.pk))
            return Response({"conversion_id": str(job.pk), "status": "pending"}, status=202)
        values = {key: str(request.data.get(key, "")) for key in ["reference", "category", "source_module", "source_record_type", "source_record_id", "source_document_id"]}
        if any(len(value) > (80 if key in ["category", "source_module", "source_record_type"] else 120) for key, value in values.items()):
            raise ValidationError("A document reference is too long.")
        version = services.upload_document(request.user, upload, {"title": title, **values})
        return Response({"id": str(version.id), "document_id": str(version.document_id), "sha256": version.sha256, "page_count": version.page_count}, status=201)


class DocumentFile(SigningView):
    def get(self, request, pk):
        self.check("download")
        version = get_object_or_404(scope(DocumentVersion.objects.all(), request.user), pk=pk, document__owner=request.user)
        return pdf_response(services.checked_bytes(version.file, version.sha256), "original.pdf")


class DocumentVersions(SigningView):
    def get(self, request, pk):
        self.check("view")
        document = get_object_or_404(scope(Document.objects.all(), request.user), pk=pk, owner=request.user)
        return Response(list(document.versions.order_by("-number").values("id", "number", "sha256", "byte_size", "page_count", "created_at")))

    def post(self, request, pk):
        self.check("create")
        document = get_object_or_404(scope(Document.objects.all(), request.user), pk=pk, owner=request.user)
        upload = request.FILES.get("file")
        if not upload:
            raise ValidationError("Upload the new PDF version.")
        version = services.upload_document(request.user, upload, {}, document=document)
        return Response({"id": version.id, "number": version.number, "sha256": version.sha256}, status=201)


class Requests(SigningView):
    def get(self, request):
        self.check("view")
        qs = self.requests()
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
        if request.query_params.get("source_document_id"):
            qs = qs.filter(document_version__document__source_document_id=request.query_params["source_document_id"])
        try:
            page = max(1, int(request.query_params.get("page", "1")))
        except ValueError:
            raise ValidationError("Choose a valid page number.")
        return Response({"count": qs.count(), "results": [serialized_request(item) for item in qs[(page - 1) * 30:page * 30]]})

    def post(self, request):
        self.check("create")
        serializer = RequestInput(data=request.data); serializer.is_valid(raise_exception=True)
        key = request.headers.get("Idempotency-Key")
        if key and len(key) > 120:
            raise ValidationError("The idempotency key must have at most 120 characters.")
        item, created = services.create_request(request.user, serializer.validated_data, key)
        return Response(serialized_request(item, True), status=201 if created else 200)


class RequestDetail(SigningView):
    def get(self, request, pk):
        self.check("view")
        return Response(serialized_request(self.item(pk), True))

    def post(self, request, pk):
        item = self.item(pk)
        action = request.data.get("action")
        if action == "submit":
            self.check("submit"); item = services.submit_request(pk, request.user)
        elif action in ("cancel", "void"):
            self.check("cancel"); item = services.close_request(pk, request.user, action, str(request.data.get("reason", "")))
        elif action in ("sign", "decline"):
            signer = get_object_or_404(item.signatories, pk=uuid_value(request.data.get("signatory_id")), user=request.user)
            self.check("approve" if signer.kind == "approver" else "sign")
            values = request.data.get("values", {})
            if not isinstance(values, dict):
                raise ValidationError("Signing field values must be an object.")
            item = services.participant_action(pk, signer.pk, actor=request.user.pk,
                consent=request.data.get("consent") is True, action=action, reason=str(request.data.get("reason", "")), values=values,
                proof=str(request.data.get("proof", "")), image=request.data.get("image", ""))
        elif action in ("reassign", "delegate"):
            self.check("submit" if action == "reassign" else "sign")
            signer_id = uuid_value(request.data.get("signatory_id"))
            get_object_or_404(item.signatories, pk=signer_id)
            try:
                target_id = int(request.data.get("target_user_id"))
            except (ValueError, TypeError):
                raise ValidationError("Choose a target participant.")
            item = services.reassign(pk, request.user, signer_id, target_id,
                str(request.data.get("reason", "")), delegated=action == "delegate")
        elif action == "resend":
            self.check("submit")
            if item.requested_by_id != request.user.pk or item.status not in ("pending_signature", "partially_signed"):
                raise ValidationError("Only the requester can resend an active request.")
            from .tasks import invite_signatories
            invite_signatories.delay(str(pk), resend=True)
        else:
            raise ValidationError("Choose submit, sign, decline, cancel, void or resend.")
        return Response(serialized_request(item, True))


def pdf_response(body, name):
    response = HttpResponse(body, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class RequestFile(SigningView):
    def get(self, request, pk, kind):
        self.check("download"); item = self.item(pk)
        if kind == "original":
            body = services.checked_bytes(item.document_version.file, item.document_version.sha256)
        elif kind == "signed" and item.output_file and item.status in ("completed", "voided"):
            body = services.checked_bytes(item.output_file, item.output_sha256)
        else:
            raise ValidationError("This document output is not available.")
        return pdf_response(body, f"{kind}-{item.pk}.pdf")


class Evidence(SigningView):
    def get(self, request, pk):
        self.check("view_audit"); item = self.item(pk)
        return Response({"schema": "sl-signing-evidence-v1", "request": serialized_request(item, True),
            "certificates": list(item.certificates.values("signatory_id", "sha256", "subject", "issuer", "serial_number", "not_before", "not_after")),
            "chain_valid": services.evidence_valid(item), "events": list(item.events.values(
                "id", "sequence", "event_type", "actor", "payload", "created_at", "previous_hash", "digest"))})


class Verify(SigningView):
    def post(self, request, pk):
        self.check("verify"); item = self.item(pk)
        if item.status not in ("completed", "voided"):
            raise ValidationError("Verification is available after completion.")
        services.checked_bytes(item.output_file, item.output_sha256)
        chain_valid = services.evidence_valid(item)
        details = {"chain_valid": chain_valid, "document_hash_matches": True, "status": item.status}
        if item.method == "certificate_based":
            # Historical validation remains possible after a configuration is deactivated.
            from .providers import ADAPTERS
            adapter_class = ADAPTERS.get(item.provider_config.adapter)
            if not adapter_class:
                raise ValidationError("The historical provider verification adapter is unavailable.")
            with TemporaryDirectory(prefix="signature-check-") as directory:
                path = Path(directory) / "signed.pdf"
                path.write_bytes(services.checked_bytes(item.output_file, item.output_sha256))
                details.update(adapter_class(item.provider_config).verify_signature(path))
            result = "cryptographic_signature" if details.get("signature") == "verified" and chain_valid else "unverified"
        else:
            result = "electronic_acceptance" if chain_valid else "invalid_evidence"
            details["cryptographic"] = False
        verification = Verification.objects.create(request=item, tenant_id=item.tenant_id, branch_id=item.branch_id, result=result, details=details)
        return Response({"reference": str(verification.reference), "result": result, **details})


class Providers(SigningView):
    def get(self, request):
        self.check("view")
        return Response(ProviderSerializer(Provider.objects.prefetch_related("capabilities"), many=True).data)

    def post(self, request):
        self.check("manage_providers")
        if not request.user.is_superuser:
            raise PermissionDenied("Only a platform administrator can change the global provider directory.")
        serializer = ProviderSerializer(data=request.data); serializer.is_valid(raise_exception=True); serializer.save()
        return Response(serializer.data, status=201)


class ProviderDetail(SigningView):
    def patch(self, request, code):
        self.check("manage_providers")
        if not request.user.is_superuser:
            raise PermissionDenied("Global providers are managed by platform administrators.")
        provider = get_object_or_404(Provider, pk=code)
        serializer = ProviderSerializer(provider, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True); serializer.save()
        return Response(serializer.data)

    def delete(self, request, code):
        self.check("manage_providers")
        if not request.user.is_superuser:
            raise PermissionDenied("Global providers are managed by platform administrators.")
        provider = get_object_or_404(Provider, pk=code)
        if provider.configurations.exists():
            provider.active = False; provider.save(update_fields=["active"])
            return Response({"archived": True})
        provider.delete(); return Response(status=204)


class Configurations(SigningView):
    def get(self, request):
        self.check("manage_providers")
        return Response(ConfigSerializer(scope(ProviderConfig.objects.all(), request.user, shared=True), many=True).data)

    def post(self, request):
        self.check("manage_providers")
        serializer = ConfigSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        tenant, branch = context(request.user); serializer.save(tenant=tenant, branch=branch)
        return Response(serializer.data, status=201)


class ConfigurationDetail(SigningView):
    def patch(self, request, pk):
        self.check("manage_providers")
        config = get_object_or_404(scope(ProviderConfig.objects.all(), request.user), pk=pk)
        if SigningRequest.objects.filter(provider_config=config).exists() or MessageDelivery.objects.filter(configuration=config).exists():
            if set(request.data) - {"active", "priority"}:
                raise ValidationError("This configuration has signing history. Create a new configuration to change its integration details.")
        serializer = ConfigSerializer(config, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True); serializer.save()
        return Response(serializer.data)

    def post(self, request, pk):
        self.check("manage_providers")
        config = get_object_or_404(scope(ProviderConfig.objects.all(), request.user), pk=pk)
        if request.data.get("action") == "test":
            return Response(adapter_for(config).validate_configuration())
        secret = request.data.get("credentials")
        if not isinstance(secret, dict) or len(json.dumps(secret)) > 16384:
            raise ValidationError("Provide provider credentials as an object of up to 16 KB.")
        if config.adapter == "generic_http_sms":
            for key in ("headers", "payload"):
                if key in secret and (not isinstance(secret[key], dict) or any(isinstance(value, (dict, list)) for value in secret[key].values())):
                    raise ValidationError("Gateway headers and payload credentials must contain simple field values.")
            if config.auth_method == "bearer" and (not isinstance(secret.get("token"), str) or not secret["token"]):
                raise ValidationError("Provide the gateway bearer token.")
            if config.auth_method == "basic" and not (secret.get("username") and secret.get("password")):
                raise ValidationError("Provide the gateway username and password.")
        ProviderCredential.objects.update_or_create(configuration=config, defaults={"ciphertext": encrypt(secret)})
        return Response({"credentials_configured": True})

    def delete(self, request, pk):
        self.check("manage_providers")
        config = get_object_or_404(scope(ProviderConfig.objects.all(), request.user), pk=pk)
        if SigningRequest.objects.filter(provider_config=config).exists() or SignatureProfile.objects.filter(provider_config=config).exists() or MessageDelivery.objects.filter(configuration=config).exists():
            config.active = False; config.save(update_fields=["active"])
            return Response({"archived": True})
        config.delete(); return Response(status=204)


class Policy(SigningView):
    def get(self, request):
        self.check("manage_settings")
        tenant, branch = context(request.user)
        policy = SigningPolicy.objects.filter(tenant=tenant, branch=branch).first()
        return Response(PolicySerializer(policy).data if policy else {"enabled": False, "allow_external": False,
            "require_otp": False, "allow_delegation": False, "reminder_days": 3,
            "permitted_methods": ["click_to_sign"], "default_expiry_days": 14, "retention_days": 2555,
            "max_document_bytes": 20971520, "approved_providers": []})

    def put(self, request):
        self.check("manage_settings")
        tenant, branch = context(request.user)
        policy = SigningPolicy.objects.filter(tenant=tenant, branch=branch).first()
        serializer = PolicySerializer(policy, data=request.data)
        serializer.is_valid(raise_exception=True); serializer.save(tenant=tenant, branch=branch)
        return Response(serializer.data)


class Profiles(SigningView):
    def get(self, request):
        self.check("view")
        return Response(ProfileSerializer(scope(SignatureProfile.objects.all(), request.user, shared=True), many=True).data)

    def post(self, request):
        self.check("manage_settings")
        tenant, branch = context(request.user)
        serializer = ProfileSerializer(data=request.data); serializer.is_valid(raise_exception=True)
        config = serializer.validated_data.get("provider_config")
        if config and not scope(ProviderConfig.objects.all(), request.user, shared=True).filter(pk=config.pk).exists():
            raise ValidationError("Choose a provider configuration for your tenant and branch.")
        serializer.save(tenant=tenant, branch=branch)
        return Response(serializer.data, status=201)


class ProfileDetail(SigningView):
    def patch(self, request, pk):
        self.check("manage_settings")
        profile = get_object_or_404(scope(SignatureProfile.objects.all(), request.user), pk=pk)
        if set(request.data) != {"active"} or not isinstance(request.data["active"], bool):
            raise ValidationError("Set active to true or false. Create a new profile to change its assurance configuration.")
        profile.active = request.data["active"]; profile.save(update_fields=["active"])
        return Response(ProfileSerializer(profile).data)


class Participants(SigningView):
    def get(self, request):
        if not any(has_active_permission(request.user, f"SL_Signatures.signature_{action}") for action in ("create", "sign", "approve")):
            raise PermissionDenied("Your role cannot select signing participants.")
        if isinstance(request.auth, ApiClient):
            self.check("create")
        tenant, branch = context(request.user)
        memberships = tenant.organization_memberships.filter(is_active=True, user__is_active=True).select_related("user")
        if branch:
            memberships = memberships.filter(Q(branch=branch) | Q(branches=branch)).distinct()
        return Response([{"id": m.user_id, "name": m.user.get_full_name() or m.user.username,
            "email": m.user.email} for m in memberships[:500]])


class Commercial(SigningView):
    def get(self, request):
        self.check("manage_subscriptions")
        subscriptions = scope(Subscription.objects.select_related("package"), request.user, shared=True)
        usage = scope(UsageRecord.objects.exclude(meter="signature_reservation"), request.user).values("meter", "currency").annotate(quantity=Sum("quantity"), cost=Sum("unit_cost"))
        return Response({"packages": PackageSerializer(Package.objects.all(), many=True).data,
            "subscriptions": [{"id": s.pk, "package": s.package_id, "source": s.source, "starts_at": s.starts_at,
                "ends_at": s.ends_at, "active": s.active} for s in subscriptions], "usage": list(usage)})

    def post(self, request):
        self.check("manage_subscriptions")
        if not request.user.is_superuser:
            raise PermissionDenied("Subscription provisioning and package pricing require a platform administrator.")
        if request.data.get("action") == "subscribe":
            from django.utils.dateparse import parse_datetime
            tenant, _branch = context(request.user)
            package = get_object_or_404(Package, pk=request.data.get("package"), active=True)
            ends_at = parse_datetime(str(request.data.get("ends_at", "")))
            if not ends_at or timezone.is_naive(ends_at) or ends_at <= timezone.now():
                raise ValidationError("Supply a future timezone-aware subscription end date.")
            source = request.data.get("source", "standalone")
            if source not in ("erp", "standalone"):
                raise ValidationError("Choose ERP or standalone entitlement.")
            subscription = Subscription.objects.create(tenant=tenant, package=package, ends_at=ends_at, source=source)
            return Response({"id": subscription.pk}, status=201)
        instance = Package.objects.filter(pk=request.data.get("code")).first()
        serializer = PackageSerializer(instance, data=request.data)
        serializer.is_valid(raise_exception=True); serializer.save()
        return Response(serializer.data)


class Integration(SigningView):
    def get(self, request):
        self.check("manage_settings")
        return Response({"clients": list(scope(ApiClient.objects.all(), request.user).values("id", "name", "key_prefix", "scopes", "active")),
            "webhooks": list(scope(Webhook.objects.all(), request.user).values("id", "url", "active")),
            "deliveries": list(scope(WebhookDelivery.objects.all(), request.user)
                .order_by("-created_at").values("id", "status", "attempts", "response_code")[:50])})

    def post(self, request):
        self.check("manage_settings")
        tenant, branch = context(request.user)
        if request.data.get("action") == "api_client":
            scopes = request.data.get("scopes", ["view", "create", "submit", "download", "verify"])
            allowed = {"view", "create", "submit", "download", "verify", "view_audit", "cancel"}
            if not isinstance(scopes, list) or not set(scopes).issubset(allowed):
                raise ValidationError("Choose supported API client scopes.")
            raw = "slsign_" + new_token()
            client = ApiClient.objects.create(tenant=tenant, branch=branch, owner=request.user,
                name=str(request.data.get("name", "API client"))[:100], key_hash=digest_token(raw), key_prefix=raw[:15], scopes=scopes)
            return Response({"id": client.pk, "key": raw, "message": "Copy this key now; it will not be shown again."}, status=201)
        if request.data.get("action") == "webhook":
            from .tasks import webhook_target
            url = str(request.data.get("url", ""))
            webhook_target(url)
            raw = new_token()
            webhook = Webhook.objects.create(tenant=tenant, branch=branch, url=url, secret_ciphertext=encrypt(raw))
            return Response({"id": webhook.pk, "secret": raw}, status=201)
        if request.data.get("action") in ("revoke_client", "disable_webhook"):
            model = ApiClient if request.data["action"] == "revoke_client" else Webhook
            instance = get_object_or_404(scope(model.objects.all(), request.user), pk=request.data.get("id"))
            instance.active = False; instance.save(update_fields=["active"])
            return Response({"active": False})
        raise ValidationError("Choose an integration action.")


class PublicThrottle(AnonRateThrottle):
    rate = "30/min"

    def get_cache_key(self, request, view):
        # Never trust a caller-controlled X-Forwarded-For header here.
        return self.cache_format % {"scope": self.scope, "ident": request.META.get("REMOTE_ADDR", "unknown")}


class PublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicThrottle]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response

    def invitation(self, request):
        token = request.data.get("token", "")
        if not isinstance(token, str) or not 30 <= len(token) <= 100:
            raise PermissionDenied("This signing invitation is unavailable or expired.")
        signer = Signatory.objects.select_related("request__document_version__document").filter(
            token_hash=digest_token(token), user__isnull=True, status="pending").first()
        if not signer or signer.request.expires_at <= timezone.now() or signer.request.status not in ("pending_signature", "partially_signed"):
            raise PermissionDenied("This signing invitation is unavailable or expired.")
        policy = services.policy_for(signer.tenant, signer.branch)
        if not policy.allow_external:
            raise PermissionDenied("External signing is currently disabled.")
        return signer


class Invitation(PublicView):
    def post(self, request):
        signer = self.invitation(request)
        if request.data.get("action") == "file":
            return pdf_response(services.checked_bytes(signer.request.document_version.file, signer.request.document_version.sha256), "original.pdf")
        return Response({"request_id": str(signer.request_id), "title": signer.request.document_version.document.title,
            "name": signer.name, "kind": signer.kind, "method": signer.request.method,
            "expires_at": signer.request.expires_at, "eligible": services.eligible(signer.request, signer),
            "requires_otp": services.policy_for(signer.tenant, signer.branch).require_otp or signer.request.method in ("email_verification", "otp_verification"),
            "fields": list(signer.fields.values("id", "field_type", "required"))})


class InvitationAction(PublicView):
    def post(self, request):
        signer = self.invitation(request)
        values = request.data.get("values", {})
        if not isinstance(values, dict):
            raise ValidationError("Signing field values must be an object.")
        # Recheck the token under the same parent lock that serializes actions.
        with transaction.atomic():
            SigningRequest.objects.select_for_update().get(pk=signer.request_id)
            signer.refresh_from_db()
            if signer.token_hash != digest_token(request.data["token"]):
                raise PermissionDenied("This invitation has already been used or replaced.")
            item = services.participant_action(signer.request_id, signer.pk, actor=f"external:{signer.pk}",
                consent=request.data.get("consent") is True, action=request.data.get("action", "sign"),
                reason=str(request.data.get("reason", "")), values=values, proof=str(request.data.get("proof", "")), image=request.data.get("image", ""))
        return Response({"status": item.status, "message": "Your action has been recorded."})


class PublicVerification(PublicView):
    def post(self, request):
        import uuid
        try:
            reference = uuid.UUID(str(request.data.get("reference", "")))
        except ValueError:
            raise ValidationError("Enter a valid verification reference.")
        verification = get_object_or_404(Verification.objects.select_related("request"), reference=reference)
        item = verification.request
        supplied_hash = request.data.get("sha256", "")
        return Response({"reference": reference, "recorded_result": verification.result, "status": item.status,
            "assurance": item.assurance, "evidence_valid": services.evidence_valid(item),
            "document_match": supplied_hash == item.output_sha256 if supplied_hash else None,
            "note": "This reports recorded evidence. Certificate trust and revocation require a fresh controlled verification."})


class ConversionStatus(SigningView):
    def get(self, request, pk):
        self.check("create")
        job = get_object_or_404(scope(DocumentConversion.objects.all(), request.user), pk=pk, owner=request.user)
        return Response({"id": job.pk, "status": job.status, "document_version_id": job.version_id, "error": job.error})


class WorkflowTemplates(SigningView):
    def get(self, request):
        self.check("view")
        return Response([{"id": w.pk, "name": w.name, "mode": w.mode, "active": w.active,
            "steps": list(w.steps.values("role", "kind", "order", "category_condition"))} for w in scope(Workflow.objects.prefetch_related("steps"), request.user, shared=True)])

    def post(self, request):
        self.check("manage_workflows")
        from rest_framework import serializers
        class StepInput(serializers.Serializer):
            role = serializers.CharField(max_length=80)
            kind = serializers.ChoiceField(choices=["signer", "approver", "witness"])
            order = serializers.IntegerField(min_value=1, max_value=100)
            category_condition = serializers.CharField(max_length=80, required=False, allow_blank=True)
        class TemplateInput(serializers.Serializer):
            name = serializers.CharField(max_length=120)
            mode = serializers.ChoiceField(choices=["sequential", "parallel"])
            steps = StepInput(many=True, min_length=1, max_length=100)
        serializer = TemplateInput(data=request.data); serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data); steps = values.pop("steps")
        if len({(step["role"], step["order"]) for step in steps}) != len(steps):
            raise ValidationError("Each workflow role and order must be unique.")
        tenant, branch = context(request.user)
        with transaction.atomic():
            workflow = Workflow.objects.create(tenant=tenant, branch=branch, **values)
            WorkflowStep.objects.bulk_create([WorkflowStep(workflow=workflow, **step) for step in steps])
        return Response({"id": workflow.pk}, status=201)


class WorkflowDetail(SigningView):
    def patch(self, request, pk):
        self.check("manage_workflows")
        workflow = get_object_or_404(scope(Workflow.objects.all(), request.user), pk=pk)
        if set(request.data) != {"active"} or not isinstance(request.data["active"], bool):
            raise ValidationError("Set active to true or false. Create a new template version to change steps.")
        workflow.active = request.data["active"]; workflow.save(update_fields=["active"])
        return Response({"active": workflow.active})


class Challenge(SigningView):
    def post(self, request, pk):
        item = self.item(pk)
        signer = get_object_or_404(item.signatories, pk=uuid_value(request.data.get("signatory_id")), user=request.user)
        self.check("approve" if signer.kind == "approver" else "sign")
        return challenge_response(request.data, signer)


class PublicChallenge(PublicView):
    def post(self, request):
        signer = self.invitation(request)
        return challenge_response(request.data, signer)


def challenge_response(data, signer):
    if data.get("action") == "verify":
        from .challenges import verify_code
        return Response({"proof": verify_code(signer.pk, data.get("code", ""))})
    from .tasks import send_verification_code
    send_verification_code.delay(str(signer.pk))
    from .messaging import notification_policy
    policy = notification_policy(signer.tenant, signer.branch)
    channel = "email" if signer.request.method == "email_verification" else policy.otp_channel
    return Response({"message": f"A verification code has been queued using the organization's {channel.upper()} channel."}, status=202)


class EvidenceArchive(SigningView):
    def get(self, request, pk):
        self.check("view_audit"); self.check("download")
        item = self.item(pk)
        if item.status not in ("completed", "voided"):
            raise ValidationError("Evidence archives are available after completion.")
        package = EvidencePackage.objects.filter(request=item).first()
        if not package:
            from .tasks import build_evidence_package
            build_evidence_package.delay(str(item.pk))
            return Response({"message": "The evidence archive is being prepared. Try again shortly."}, status=202)
        body = services.checked_bytes(package.file, package.sha256)
        response = HttpResponse(body, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="evidence-{item.pk}.zip"'
        response["Cache-Control"] = "private, no-store"
        return response


class NotificationSettings(SigningView):
    def get(self, request):
        self.check("manage_settings")
        from .messaging import notification_policy
        tenant, branch = context(request.user)
        policy = notification_policy(tenant, branch)
        return Response({"email_enabled": policy.email_enabled, "sms_enabled": policy.sms_enabled,
            "invite_by_email": policy.invite_by_email, "invite_by_sms": policy.invite_by_sms,
            "otp_channel": policy.otp_channel, "sms_configuration": policy.sms_configuration_id})

    def put(self, request):
        self.check("manage_settings")
        from rest_framework import serializers
        class Input(serializers.ModelSerializer):
            class Meta:
                model = NotificationPolicy
                fields = ["email_enabled", "sms_enabled", "invite_by_email", "invite_by_sms", "otp_channel", "sms_configuration"]
        tenant, branch = context(request.user)
        instance = NotificationPolicy.objects.filter(tenant=tenant, branch=branch).first()
        serializer = Input(instance, data=request.data); serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        config = values.get("sms_configuration")
        if config and (not scope(ProviderConfig.objects.all(), request.user, shared=True).filter(pk=config.pk).exists() or config.adapter != "generic_http_sms"):
            raise ValidationError("Choose this organization's SMS gateway configuration.")
        if values.get("sms_enabled") and not config:
            raise ValidationError("Select an SMS gateway before enabling SMS.")
        serializer.save(tenant=tenant, branch=branch)
        return Response(serializer.data)


class MessageHistory(SigningView):
    def get(self, request):
        self.check("manage_providers")
        return Response(list(scope(MessageDelivery.objects.all(), request.user).order_by("-created_at").values(
            "id", "configuration_id", "purpose", "status", "attempts", "response_code", "provider_reference", "error", "created_at")[:100]))
