from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail, get_connection
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from .views import PublicView
from .models import AccountRegistration, Package, Subscription, SigningPolicy
from .security import digest_token, new_token


class Register(PublicView):
    def post(self, request):
        if not getattr(settings, "SIGNING_SELF_REGISTRATION", False):
            raise ValidationError("Self-registration is unavailable. Contact the signing service administrator.")
        class Input(serializers.Serializer):
            organization_name = serializers.CharField(max_length=200)
            organization_code = serializers.SlugField(max_length=60)
            name = serializers.CharField(max_length=150)
            email = serializers.EmailField()
            password = serializers.CharField(max_length=200, min_length=10, trim_whitespace=False)
        serializer = Input(data=request.data); serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        from Platform_Core.models import Tenant, TenantSettings, TenantBranch, OrganizationMembership, TenantUserProfile, ModuleDefinition, TenantModuleActivation
        if get_user_model().objects.filter(email__iexact=values["email"]).exists():
            return Response({"message": "If this address is eligible, check your email for the next step."}, status=202)
        if Tenant.objects.filter(code=values["organization_code"]).exists():
            raise ValidationError({"organization_code": "This organization code is unavailable."})
        package = Package.objects.filter(code=getattr(settings, "SIGNING_TRIAL_PACKAGE_CODE", "starter"), active=True, trial_days__gt=0).first()
        if not package:
            raise ValidationError("Signing trial registration is not currently configured.")
        user = get_user_model()(username=f"signing_{new_token()[:24]}", email=values["email"].lower(), first_name=values["name"], is_active=False)
        try:
            validate_password(values["password"], user)
        except DjangoValidationError as exc:
            raise ValidationError({"password": exc.messages}) from None
        user.set_password(values["password"])
        raw = new_token()
        frontend = settings.ERP_FRONTEND_URL.rstrip("/")
        if not frontend or (not settings.DEBUG and not frontend.startswith("https://")):
            raise ValidationError("The signing frontend address is not configured for registration.")
        with transaction.atomic():
            user.save()
            tenant = Tenant.objects.create(name=values["organization_name"], code=values["organization_code"], is_active=False, status="draft")
            branch = TenantBranch.objects.create(tenant=tenant, name="Main")
            TenantSettings.objects.create(tenant=tenant, workspace_name="Digital Signature")
            TenantUserProfile.objects.create(user=user, tenant=tenant, branch=branch, is_tenant_admin=True)
            OrganizationMembership.objects.create(user=user, tenant=tenant, branch=branch, is_default=True, is_org_admin=True, is_active=True, role="owner")
            for slug in ("platform-core", "digital-signatures"):
                module, _ = ModuleDefinition.objects.get_or_create(slug=slug, defaults={"name": slug.replace("-", " ").title()})
                TenantModuleActivation.objects.create(tenant=tenant, module=module, status="disabled")
            registration = AccountRegistration.objects.create(tenant=tenant, branch=branch, user=user,
                token_hash=digest_token(raw), expires_at=timezone.now() + timedelta(hours=24))
            try:
                send_mail("Activate your Digital Signature account", f"Activate your organization: {frontend}/signing/activate#token={raw}\n"
                    f"Organization code: {tenant.code}\nYour username: {user.username}\nThis link expires in 24 hours.",
                    settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False, connection=get_connection(timeout=15))
            except Exception:
                raise ValidationError("The activation email could not be sent. Try again later.") from None
        return Response({"message": "Check your email to activate the organization. The activation link expires in 24 hours."}, status=202)


class Activate(PublicView):
    def post(self, request):
        token = request.data.get("token", "")
        if not isinstance(token, str) or not 30 <= len(token) <= 100:
            raise ValidationError("This activation link is unavailable or expired.")
        with transaction.atomic():
            registration = AccountRegistration.objects.select_for_update().select_related("tenant", "user").filter(token_hash=digest_token(token)).first()
            if not registration or registration.activated_at or registration.expires_at <= timezone.now():
                raise ValidationError("This activation link is unavailable or expired.")
            package = Package.objects.filter(code=getattr(settings, "SIGNING_TRIAL_PACKAGE_CODE", "starter"), active=True, trial_days__gt=0).first()
            if not package:
                raise ValidationError("An administrator must configure a signing trial package.")
            registration.user.is_active = True; registration.user.save(update_fields=["is_active"])
            registration.tenant.is_active, registration.tenant.status = True, "active"
            registration.tenant.save(update_fields=["is_active", "status"])
            # Standalone trial is independently entitled; ERP module activation remains disabled.
            Subscription.objects.create(tenant=registration.tenant, package=package, source="standalone",
                ends_at=timezone.now() + timedelta(days=package.trial_days))
            SigningPolicy.objects.create(tenant=registration.tenant, enabled=True,
                permitted_methods=["click_to_sign", "drawn_signature", "uploaded_signature", "email_verification", "otp_verification"])
            registration.activated_at = timezone.now(); registration.save(update_fields=["activated_at"])
        return Response({"message": "Your organization is active. Sign in using the username from your activation email.", "organization_code": registration.tenant.code})
