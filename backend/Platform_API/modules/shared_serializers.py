# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
from datetime import timedelta

from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.utils import OperationalError, ProgrammingError
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from Platform_Core.audit import log_business_event

from Platform_Core.platform import sync_subscription_modules
from Platform_Core.models import (
    AuditAccessLog,
    AuditEventLog,
    BackupPolicy,
    DocumentTemplate,
    Industry,
    IntegrationEndpoint,
    LicenseKey,
    ModuleDefinition,
    OrganizationBranchRoleAssignment,
    OrganizationMembership,
    PlanModule,
    PlatformBrandingSettings,
    PricingRule,
    PricingRuleType,
    SubscriptionPlan,
    SubscriptionBillingRequest,
    Tenant,
    TenantBranch,
    TenantExportJob,
    TenantModuleActivation,
    TenantOffboardingRequest,
    TenantPurgeJob,
    TenantSettings,
    TenantSubscription,
    TenantUserProfile,
    WorkspaceMenuItem,
    WorkspaceMenuSection,
    WorkspaceRoleMenuItem,
    WorkflowDefinition,
    WorkflowEntityBinding,
    WorkflowInboxItem,
    WorkflowNodeDefinition,
    WorkflowStepDefinition,
    WorkflowTransitionDefinition,
)


PROTECTED_SHARED_ROLE_NAMES = {"Superadmin", "Platform Admin", "Tenant Admin"}
TENANT_ASSIGNABLE_SHARED_ROLE_NAMES = {"Finance", "Operator"}


def tenant_role_prefix(tenant_id):
    return f"tenant:{tenant_id}:"


def role_scope_for_name(name, tenant_id=None):
    if tenant_id and name.startswith(tenant_role_prefix(tenant_id)):
        return "tenant"
    if name.startswith("tenant:"):
        return "tenant"
    return "system"


def display_role_name(name, tenant_id=None):
    if tenant_id and name.startswith(tenant_role_prefix(tenant_id)):
        return name[len(tenant_role_prefix(tenant_id)) :]
    if name.startswith("tenant:"):
        parts = name.split(":", 2)
        if len(parts) == 3 and parts[2]:
            return parts[2]
    return name


def role_is_assignable(name, tenant_id=None):
    if name in PROTECTED_SHARED_ROLE_NAMES:
        return False
    if name in TENANT_ASSIGNABLE_SHARED_ROLE_NAMES:
        return True
    return role_scope_for_name(name, tenant_id) == "tenant"


def role_is_editable(name, tenant_id=None, is_superadmin=False):
    if is_superadmin:
        return True
    return role_scope_for_name(name, tenant_id) == "tenant"


class IndustrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Industry
        fields = (
            "id",
            "slug",
            "name",
            "description",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )


class ModuleDefinitionSerializer(serializers.ModelSerializer):
    industries = IndustrySerializer(many=True, read_only=True)
    plan_count = serializers.SerializerMethodField()
    active_tenant_count = serializers.SerializerMethodField()
    active_subscription_count = serializers.SerializerMethodField()
    industry_ids = serializers.PrimaryKeyRelatedField(
        source="industries",
        queryset=Industry.objects.all(),
        many=True,
        write_only=True,
        required=False,
    )

    class Meta:
        model = ModuleDefinition
        fields = (
            "id",
            "slug",
            "name",
            "category",
            "scope",
            "description",
            "is_core",
            "is_active",
            "industries",
            "plan_count",
            "active_tenant_count",
            "active_subscription_count",
            "industry_ids",
            "config_schema",
            "created_at",
            "updated_at",
        )

    def get_plan_count(self, obj):
        return obj.plan_assignments.count()

    def get_active_tenant_count(self, obj):
        return obj.tenant_activations.filter(status__in=("enabled", "trial")).values("tenant_id").distinct().count()

    def get_active_subscription_count(self, obj):
        return obj.tenant_activations.filter(status__in=("enabled", "trial"), subscription__isnull=False).values("subscription_id").distinct().count()


class PlanModuleSerializer(serializers.ModelSerializer):
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(
        source="module",
        queryset=ModuleDefinition.objects.all(),
        write_only=True,
    )

    class Meta:
        model = PlanModule
        fields = (
            "id",
            "module",
            "module_id",
            "is_enabled",
            "usage_limit",
            "config",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        module = attrs.get("module") or getattr(self.instance, "module", None)
        if module is not None and module.scope == "platform_admin":
            raise serializers.ValidationError(
                {"module_id": "Platform admin modules cannot be assigned to organization subscription plans."}
            )
        enabled = attrs.get("is_enabled", getattr(self.instance, "is_enabled", True))
        if module is not None and enabled and not module.is_active:
            raise serializers.ValidationError({"module_id": "Only active modules can be enabled in subscription plans."})
        return attrs


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    modules = PlanModuleSerializer(many=True, read_only=True)

    class Meta:
        model = SubscriptionPlan
        fields = (
            "id",
            "code",
            "name",
            "billing_period",
            "price",
            "currency",
            "trial_days",
            "max_users",
            "max_branches",
            "max_devices",
            "max_monthly_transactions",
            "is_active",
            "features",
            "modules",
            "created_at",
            "updated_at",
        )


class TenantSummarySerializer(serializers.ModelSerializer):
    industry = IndustrySerializer(read_only=True)

    class Meta:
        model = Tenant
        fields = ("id", "name", "code", "industry", "status", "primary_domain", "default_currency")


class TenantSerializer(serializers.ModelSerializer):
    # Profile and Invoicing edit the same issuer details, without duplicating data.
    postal_address = serializers.CharField(source="settings.invoice_address", required=False, allow_blank=True)
    website = serializers.URLField(source="settings.invoice_website", required=False, allow_blank=True, max_length=500)
    tax_number = serializers.CharField(source="settings.invoice_tax_number", required=False, allow_blank=True, max_length=80)
    industry = IndustrySerializer(read_only=True)
    industry_id = serializers.PrimaryKeyRelatedField(
        source="industry",
        queryset=Industry.objects.filter(is_active=True),
        write_only=True,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Tenant
        fields = (
            "id",
            "name",
            "code",
            "legal_name",
            "subdomain",
            "primary_domain",
            "public_ip_address",
            "contact_email",
            "contact_phone",
            "postal_address",
            "website",
            "tax_number",
            "industry",
            "industry_id",
            "default_currency",
            "timezone",
            "status",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in ("postal_address", "website", "tax_number"):
            data[field] = data.get(field) or ""
        return data

    @transaction.atomic
    def create(self, validated_data):
        from SL_ERP.product import is_standalone_product
        if is_standalone_product():
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Organization creation is disabled on standalone installations.')
        issuer_details = validated_data.pop("settings", {})
        tenant = super().create(validated_data)
        if issuer_details:
            TenantSettings.objects.update_or_create(tenant=tenant, defaults=issuer_details)
        return tenant

    @transaction.atomic
    def update(self, instance, validated_data):
        issuer_details = validated_data.pop("settings", {})
        tenant = super().update(instance, validated_data)
        if issuer_details:
            TenantSettings.objects.update_or_create(tenant=tenant, defaults=issuer_details)
            # DRF may serialize the previously cached reverse one-to-one relation.
            tenant._state.fields_cache.pop("settings", None)
        return tenant


class PricingRuleTypeSerializer(serializers.ModelSerializer):
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(
        source="module",
        queryset=ModuleDefinition.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = PricingRuleType
        fields = (
            "id",
            "slug",
            "name",
            "description",
            "module",
            "module_id",
            "config_schema",
            "is_active",
            "created_at",
            "updated_at",
        )


class PricingRuleSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant",
        queryset=Tenant.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(source="module", queryset=ModuleDefinition.objects.all(), write_only=True)
    rule_type = PricingRuleTypeSerializer(read_only=True)
    rule_type_id = serializers.PrimaryKeyRelatedField(
        source="rule_type",
        queryset=PricingRuleType.objects.filter(is_active=True),
        write_only=True,
    )

    class Meta:
        model = PricingRule
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "module",
            "module_id",
            "rule_type",
            "rule_type_id",
            "name",
            "priority",
            "is_active",
            "adjustment_mode",
            "amount",
            "conditions",
            "metadata",
            "created_at",
            "updated_at",
        )


class TenantSubscriptionSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True)
    plan = SubscriptionPlanSerializer(read_only=True)
    plan_id = serializers.PrimaryKeyRelatedField(
        source="plan", queryset=SubscriptionPlan.objects.all(), write_only=True
    )

    class Meta:
        model = TenantSubscription
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "plan",
            "plan_id",
            "status",
            "start_date",
            "end_date",
            "grace_until",
            "auto_renew",
            "amount",
            "currency",
            "metadata",
            "created_at",
            "updated_at",
        )

    def _resolve_demo_period(self, plan, validated_data):
        demo_days = validated_data.get("metadata", {}).get("demo_days")
        if demo_days in (None, ""):
            demo_days = plan.trial_days
        try:
            demo_days = int(demo_days or 0)
        except (TypeError, ValueError):
            raise serializers.ValidationError({"metadata": "demo_days must be a whole number."})
        if demo_days < 0:
            raise serializers.ValidationError({"metadata": "demo_days cannot be negative."})
        return demo_days

    def create(self, validated_data):
        plan = validated_data["plan"]
        status_value = validated_data.get("status") or "trial"
        demo_days = self._resolve_demo_period(plan, validated_data)
        if status_value == "trial" and not validated_data.get("end_date") and demo_days > 0:
            start_date = validated_data.get("start_date") or timezone.localdate()
            validated_data["end_date"] = start_date + timedelta(days=demo_days)
        subscription = super().create(validated_data)
        sync_subscription_modules(subscription)
        return subscription

    def update(self, instance, validated_data):
        plan = validated_data.get("plan", instance.plan)
        next_status = validated_data.get("status", instance.status)
        if next_status == "trial" and "end_date" not in validated_data:
            demo_days = self._resolve_demo_period(plan, validated_data if validated_data else {"metadata": instance.metadata})
            if demo_days > 0:
                start_date = validated_data.get("start_date", instance.start_date) or timezone.localdate()
                validated_data["end_date"] = start_date + timedelta(days=demo_days)
        subscription = super().update(instance, validated_data)
        sync_subscription_modules(subscription)
        return subscription


class SubscriptionBillingRequestSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True, required=False)
    subscription = TenantSubscriptionSerializer(read_only=True)
    subscription_id = serializers.PrimaryKeyRelatedField(
        source="subscription",
        queryset=TenantSubscription.objects.select_related("tenant", "plan").all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    gateway = serializers.SerializerMethodField()
    gateway_id = serializers.PrimaryKeyRelatedField(
        source="gateway",
        queryset=IntegrationEndpoint.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )

    def get_gateway(self, obj):
        gateway = getattr(obj, "gateway", None)
        if gateway is None:
            return None
        return IntegrationEndpointSerializer(gateway, context=self.context).data

    class Meta:
        model = SubscriptionBillingRequest
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "subscription",
            "subscription_id",
            "gateway",
            "gateway_id",
            "checkout_reference",
            "payment_provider",
            "amount",
            "currency",
            "phone_number",
            "status",
            "external_reference",
            "request_payload",
            "response_payload",
            "processed_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "checkout_reference",
            "payment_provider",
            "request_payload",
            "response_payload",
            "processed_at",
        )


class LicenseKeySerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True)
    subscription_id = serializers.PrimaryKeyRelatedField(
        source="subscription",
        queryset=TenantSubscription.objects.all(),
        write_only=True,
        allow_null=True,
        required=False,
    )

    class Meta:
        model = LicenseKey
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "subscription",
            "subscription_id",
            "license_key",
            "status",
            "activation_date",
            "expiry_date",
            "seats",
            "device_limit",
            "offline_grace_days",
            "last_validated_at",
            "notes",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("subscription",)


class TenantModuleActivationSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True)
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(
        source="module", queryset=ModuleDefinition.objects.all(), write_only=True
    )
    subscription_id = serializers.PrimaryKeyRelatedField(
        source="subscription",
        queryset=TenantSubscription.objects.all(),
        write_only=True,
        allow_null=True,
        required=False,
    )

    class Meta:
        model = TenantModuleActivation
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "module",
            "module_id",
            "subscription",
            "subscription_id",
            "status",
            "enabled_at",
            "expires_at",
            "config",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("subscription",)


class IntegrationEndpointSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True)

    class Meta:
        model = IntegrationEndpoint
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "name",
            "integration_type",
            "transport",
            "provider",
            "base_url",
            "auth_type",
            "is_active",
            "is_primary",
            "timeout_seconds",
            "credentials",
            "connection_settings",
            "healthcheck_path",
            "created_at",
            "updated_at",
        )


class DocumentTemplateSerializer(serializers.ModelSerializer):
    layout_key = serializers.SerializerMethodField()
    layout_description = serializers.SerializerMethodField()

    def get_layout_key(self, obj):
        from Platform_Core.document_styles import template_style
        return template_style(obj)[0]

    def get_layout_description(self, obj):
        from Platform_Core.document_styles import template_style
        return template_style(obj)[1]

    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant", queryset=Tenant.objects.all(), write_only=True, allow_null=True, required=False
    )

    class Meta:
        model = DocumentTemplate
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "name",
            "document_type",
            "engine",
            "is_default",
            "is_active",
            "subject_template",
            "body_template",
            "stylesheet",
            "version", "layout_key", "layout_description",
            "created_at",
            "updated_at",
        )


class BackupPolicySerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(
        source="tenant",
        queryset=Tenant.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    tenant_name = serializers.SerializerMethodField()
    is_global = serializers.SerializerMethodField()

    class Meta:
        model = BackupPolicy
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "tenant_name",
            "is_global",
            "name",
            "frequency",
            "retention_days",
            "storage_backend",
            "target_path",
            "last_successful_backup",
            "last_backup_file",
            "last_backup_size_bytes",
            "is_active",
            "options",
            "created_at",
            "updated_at",
        )

    def get_tenant_name(self, obj):
        return obj.tenant.name if obj.tenant else "General"

    def get_is_global(self, obj):
        return obj.tenant_id is None


class TenantOffboardingRequestSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    requested_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TenantOffboardingRequest
        fields = (
            "id",
            "tenant",
            "status",
            "requested_at",
            "requested_by",
            "requested_by_name",
            "approved_at",
            "approved_by",
            "approved_by_name",
            "retention_until",
            "export_requested",
            "notes",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_requested_by_name(self, obj):
        if obj.requested_by is None:
            return None
        return obj.requested_by.get_full_name() or obj.requested_by.username

    def get_approved_by_name(self, obj):
        if obj.approved_by is None:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username


class TenantExportJobSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    requested_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TenantExportJob
        fields = (
            "id",
            "tenant",
            "offboarding_request",
            "requested_by",
            "requested_by_name",
            "status",
            "export_format",
            "storage_backend",
            "artifact_path",
            "artifact_checksum",
            "artifact_size_bytes",
            "row_counts",
            "started_at",
            "completed_at",
            "failure_reason",
            "metadata",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_requested_by_name(self, obj):
        if obj.requested_by is None:
            return None
        return obj.requested_by.get_full_name() or obj.requested_by.username


class TenantPurgeJobSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    requested_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = TenantPurgeJob
        fields = (
            "id",
            "tenant",
            "offboarding_request",
            "requested_by",
            "requested_by_name",
            "approved_by",
            "approved_by_name",
            "status",
            "scheduled_for",
            "started_at",
            "completed_at",
            "failure_reason",
            "summary",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_requested_by_name(self, obj):
        if obj.requested_by is None:
            return None
        return obj.requested_by.get_full_name() or obj.requested_by.username

    def get_approved_by_name(self, obj):
        if obj.approved_by is None:
            return None
        return obj.approved_by.get_full_name() or obj.approved_by.username


class GroupSummarySerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    is_system = serializers.SerializerMethodField()
    is_editable = serializers.SerializerMethodField()
    is_assignable = serializers.SerializerMethodField()

    def _tenant_id(self):
        return self.context.get("tenant_id")

    def _is_superadmin(self):
        return bool(self.context.get("is_superadmin"))

    def get_display_name(self, obj):
        return display_role_name(obj.name, self._tenant_id())

    def get_scope(self, obj):
        return role_scope_for_name(obj.name, self._tenant_id())

    def get_is_system(self, obj):
        return self.get_scope(obj) == "system"

    def get_is_editable(self, obj):
        return role_is_editable(obj.name, self._tenant_id(), self._is_superadmin())

    def get_is_assignable(self, obj):
        return role_is_assignable(obj.name, self._tenant_id())

    class Meta:
        model = Group
        fields = ("id", "name", "display_name", "scope", "is_system", "is_editable", "is_assignable")


class ContentTypeSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = ContentType
        fields = ("id", "app_label", "model")


class PermissionSummarySerializer(serializers.ModelSerializer):
    content_type = ContentTypeSummarySerializer(read_only=True)

    class Meta:
        model = Permission
        fields = ("id", "name", "codename", "content_type")


class GroupDetailSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    is_system = serializers.SerializerMethodField()
    is_editable = serializers.SerializerMethodField()
    is_assignable = serializers.SerializerMethodField()
    permissions = PermissionSummarySerializer(many=True, read_only=True)
    permission_ids = serializers.PrimaryKeyRelatedField(
        source="permissions",
        queryset=Permission.objects.all(),
        many=True,
        write_only=True,
        required=False,
    )

    def _tenant_id(self):
        return self.context.get("tenant_id")

    def _is_superadmin(self):
        return bool(self.context.get("is_superadmin"))

    def get_display_name(self, obj):
        return display_role_name(obj.name, self._tenant_id())

    def get_scope(self, obj):
        return role_scope_for_name(obj.name, self._tenant_id())

    def get_is_system(self, obj):
        return self.get_scope(obj) == "system"

    def get_is_editable(self, obj):
        return role_is_editable(obj.name, self._tenant_id(), self._is_superadmin())

    def get_is_assignable(self, obj):
        return role_is_assignable(obj.name, self._tenant_id())

    class Meta:
        model = Group
        fields = (
            "id",
            "name",
            "display_name",
            "scope",
            "is_system",
            "is_editable",
            "is_assignable",
            "permissions",
            "permission_ids",
        )


class TenantBranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantBranch
        fields = ("id", "tenant", "name", "address", "email", "phone", "is_active", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")


class TenantSettingsSerializer(serializers.ModelSerializer):
    smtp_password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    smtp_password_configured = serializers.SerializerMethodField(read_only=True)
    logo_url = serializers.SerializerMethodField()
    logo_file = serializers.ImageField(required=False, allow_null=True)
    login_page_config = serializers.JSONField(required=False)
    footer_menu = serializers.JSONField(required=False)
    landing_page_config = serializers.JSONField(required=False)
    document_status_policy = serializers.JSONField(required=False)
    invoice_template_id = serializers.PrimaryKeyRelatedField(
        source="invoice_template",
        queryset=DocumentTemplate.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    estimate_template_id = serializers.PrimaryKeyRelatedField(
        source="estimate_template",
        queryset=DocumentTemplate.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    receipt_template_id = serializers.PrimaryKeyRelatedField(
        source="receipt_template",
        queryset=DocumentTemplate.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    statement_template_id = serializers.PrimaryKeyRelatedField(
        source="statement_template",
        queryset=DocumentTemplate.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    purchase_order_template_id = serializers.PrimaryKeyRelatedField(
        source="purchase_order_template",
        queryset=DocumentTemplate.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    report_template_id = serializers.PrimaryKeyRelatedField(
        source="report_template", queryset=DocumentTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    report_template = DocumentTemplateSerializer(read_only=True)
    invoice_template = DocumentTemplateSerializer(read_only=True)
    estimate_template = DocumentTemplateSerializer(read_only=True)
    receipt_template = DocumentTemplateSerializer(read_only=True)
    statement_template = DocumentTemplateSerializer(read_only=True)
    purchase_order_template = DocumentTemplateSerializer(read_only=True)
    primary_color = serializers.RegexField(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", required=False, allow_blank=True)
    secondary_color = serializers.RegexField(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", required=False, allow_blank=True)
    accent_color = serializers.RegexField(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", required=False, allow_blank=True)
    sidebar_color = serializers.RegexField(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$", required=False, allow_blank=True)
    session_timeout_minutes = serializers.IntegerField(min_value=5, max_value=1440, required=False)

    class Meta:
        model = TenantSettings
        fields = (
            "id", "tenant", "logo_url", "logo_file", "primary_color", "workspace_name",
            "secondary_color", "accent_color", "sidebar_color",
            "login_page_config", "footer_menu", "landing_page_config", "support_email",
            "invoice_prefix", "footer_text", "default_tax_name", "default_tax_rate",
            "invoice_address", "invoice_tax_number", "invoice_website", "invoice_payment_instructions",
            "print_qr_codes_enabled",
            "invoice_template", "invoice_template_id",
            "estimate_template", "estimate_template_id",
            "receipt_template", "receipt_template_id",
            "statement_template", "statement_template_id",
            "purchase_order_template", "purchase_order_template_id",
            "report_template", "report_template_id",
            "smtp_host", "smtp_port", "smtp_user", "smtp_password", "smtp_use_tls", "smtp_use_ssl",
            "smtp_allow_insecure_ssl", "smtp_password_configured",
            "session_timeout_minutes",
            "show_dashboard",
            "default_payment_terms_days",
            "teller_receipt_latest_records", "teller_receipt_max_age_hours",
            "allow_shared_weighbridge_vehicles",
            "document_status_policy",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "tenant", "created_at", "updated_at")

    def get_logo_url(self, obj):
        if getattr(obj, "logo_file", None):
            try:
                return obj.logo_file.url
            except Exception:
                pass
        return obj.logo_url

    def get_smtp_password_configured(self, obj):
        # Never return the SMTP secret itself; administrators only need to know
        # whether a saved credential is available for mail delivery.
        return bool(obj.smtp_password)


    def validate(self, attrs):
        use_tls = attrs.get("smtp_use_tls", getattr(self.instance, "smtp_use_tls", True))
        use_ssl = attrs.get("smtp_use_ssl", getattr(self.instance, "smtp_use_ssl", False))
        if use_tls and use_ssl:
            raise serializers.ValidationError({
                "smtp_use_ssl": "Choose either SSL/TLS or STARTTLS, not both."
            })
        return attrs

    def update(self, instance, validated_data):
        password = validated_data.pop("smtp_password", None)
        instance = super().update(instance, validated_data)
        if password:
            instance.smtp_password = password
            instance.save(update_fields=["smtp_password"])
        if getattr(instance, "logo_file", None):
            try:
                instance.logo_url = instance.logo_file.url
                instance.save(update_fields=["logo_url"])
            except Exception:
                pass
        return instance


class PlatformBrandingSettingsSerializer(serializers.ModelSerializer):
    print_qr_codes_enabled = serializers.BooleanField(required=False)
    logo_url = serializers.CharField(required=False, allow_blank=True)
    logo_file = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = PlatformBrandingSettings
        fields = (
            "id", "branding_mode", "dedicated_tenant", "platform_name",
            "logo_url", "logo_file", "primary_color", "footer_text", "support_email",
            "login_page_config", "footer_menu", "landing_page_config", "print_qr_codes_enabled",
            "created_at", "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def to_representation(self, obj):
        data = super().to_representation(obj)
        if getattr(obj, "logo_file", None):
            try:
                data["logo_url"] = obj.logo_file.url
            except Exception:
                pass
        return data

    def validate(self, attrs):
        mode = attrs.get("branding_mode", getattr(self.instance, "branding_mode", "saas"))
        dedicated_tenant = attrs.get("dedicated_tenant", getattr(self.instance, "dedicated_tenant", None))
        if mode == PlatformBrandingSettings.MODE_DEDICATED and not dedicated_tenant:
            raise serializers.ValidationError({"dedicated_tenant": "Choose a tenant when dedicated branding is enabled."})
        return attrs

    def update(self, instance, validated_data):
        enabled = validated_data.pop("print_qr_codes_enabled", None)
        if enabled is not None or "login_page_config" in validated_data:
            config = dict(validated_data.get("login_page_config", instance.login_page_config) or {})
            config["print_qr_codes_enabled"] = instance.print_qr_codes_enabled if enabled is None else enabled
            validated_data["login_page_config"] = config
        instance = super().update(instance, validated_data)
        if getattr(instance, "logo_file", None):
            try:
                instance.logo_url = instance.logo_file.url
                instance.save(update_fields=["logo_url"])
            except Exception:
                pass
        return instance


class TenantUserProfileSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)

    class Meta:
        model = TenantUserProfile
        fields = (
            "id", "user_id", "username", "first_name", "last_name", "email",
            "tenant", "tenant_name", "branch", "branch_name",
            "is_tenant_admin", "job_title", "avatar_url", "created_at", "updated_at",
        )


class OrganizationMembershipSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    tenant_code = serializers.CharField(source="tenant.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    branch_ids = serializers.SerializerMethodField()
    branches = serializers.SerializerMethodField()
    role_display = serializers.SerializerMethodField()
    branch_role_assignments = serializers.SerializerMethodField()

    def get_branch_ids(self, obj):
        branch_ids = list(obj.branches.values_list("id", flat=True))
        if obj.branch_id and obj.branch_id not in branch_ids:
            branch_ids.insert(0, obj.branch_id)
        return branch_ids

    def get_branches(self, obj):
        branches = list(obj.branches.order_by("name").values("id", "name"))
        if obj.branch_id and not any(branch["id"] == obj.branch_id for branch in branches):
            branches.insert(0, {"id": obj.branch_id, "name": obj.branch.name})
        return branches

    def get_role_display(self, obj):
        if obj.role_group_name:
            return display_role_name(obj.role_group_name, obj.tenant_id)
        return obj.get_role_display()

    def get_branch_role_assignments(self, obj):
        assignments = obj.branch_role_assignments.filter(is_active=True).select_related("branch", "role_group")
        return [
            {
                "id": assignment.id,
                "branch_id": assignment.branch_id,
                "branch_name": assignment.branch.name,
                "role_group_id": assignment.role_group_id,
                "role_group_name": assignment.role_group.name,
                "role_display": display_role_name(assignment.role_group.name, obj.tenant_id),
                "is_active": assignment.is_active,
            }
            for assignment in assignments
        ]

    class Meta:
        model = OrganizationMembership
        fields = (
            "id",
            "tenant",
            "tenant_name",
            "tenant_code",
            "branch",
            "branch_name",
            "branch_ids",
            "branches",
            "role",
            "role_group_name",
            "role_display",
            "branch_role_assignments",
            "active_role_group_name",
            "is_org_admin",
            "is_default",
            "is_active",
            "job_title",
            "created_at",
            "updated_at",
        )


class UserProfileSerializer(serializers.ModelSerializer):
    groups = GroupSummarySerializer(many=True, read_only=True)
    group_ids = serializers.PrimaryKeyRelatedField(
        source="groups",
        queryset=Group.objects.all(),
        many=True,
        write_only=True,
        required=False,
    )
    permissions = serializers.SerializerMethodField()
    organization_id = serializers.SerializerMethodField()
    organization_name = serializers.SerializerMethodField()
    tenant_id = serializers.SerializerMethodField()
    tenant_name = serializers.SerializerMethodField()
    branch_id = serializers.SerializerMethodField()
    branch_name = serializers.SerializerMethodField()
    branch_ids = serializers.SerializerMethodField()
    assigned_branches = serializers.SerializerMethodField()
    job_title = serializers.SerializerMethodField()
    is_org_admin = serializers.SerializerMethodField()
    is_tenant_admin = serializers.SerializerMethodField()
    memberships = serializers.SerializerMethodField()
    departments = serializers.SerializerMethodField()
    active_membership_id = serializers.SerializerMethodField()
    active_role = serializers.SerializerMethodField()
    active_role_group_name = serializers.SerializerMethodField()
    available_roles = serializers.SerializerMethodField()
    session_timeout_minutes = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "is_active",
            "is_staff",
            "is_superuser",
            "groups",
            "group_ids",
            "permissions",
            "last_login",
            "date_joined",
            "organization_id",
            "organization_name",
            "tenant_id",
            "tenant_name",
            "branch_id",
            "branch_name",
            "branch_ids",
            "assigned_branches",
            "job_title",
            "is_org_admin",
            "is_tenant_admin",
            "memberships",
            "departments",
            "active_membership_id",
            "active_role",
            "active_role_group_name",
            "available_roles",
            "session_timeout_minutes",
        )

    def _workspace_groups(self, obj):
        groups = obj.groups.all()
        membership = self._active_membership(obj)
        if membership and not obj.is_superuser:
            groups = groups.filter(Q(name__startswith=tenant_role_prefix(membership.tenant_id)) | ~Q(name__startswith='tenant:'))
            if not membership.is_org_admin:
                groups = groups.exclude(name__in=PROTECTED_SHARED_ROLE_NAMES | {'Super Admin'})
        return groups

    def get_permissions(self, obj):
        membership = self._active_membership(obj)
        active_role_name = membership.effective_role_group_name() if membership else ''
        groups = self._workspace_groups(obj)
        if active_role_name and not obj.is_superuser:
            groups = groups.filter(name=active_role_name)
        permissions = set(f'{app}.{code}' for app, code in Permission.objects.filter(group__in=groups).values_list('content_type__app_label', 'codename'))
        if not active_role_name:
            permissions.update(f'{app}.{code}' for app, code in obj.user_permissions.values_list('content_type__app_label', 'codename'))
        if obj.is_superuser:
            permissions.update(obj.get_all_permissions())
        if membership:
            # Departments are an optional Procurement capability. A tenant can
            # operate without it, including while its optional schema has not
            # yet been migrated. It must never prevent authentication.
            try:
                from SL_ERP.product import includes_app
                from Platform_Core.models import Department
                if includes_app("SL_Procurement") and Department.objects.filter(tenant_id=membership.tenant_id, is_active=True).filter(Q(head=obj) | Q(deputy=obj)).exists():
                    permissions.update(f'SL_Procurement.{name}' for name in ['view_department', 'view_requisition', 'change_requisition', 'add_requisition', 'consolidate_requisitions'])
            except (ImportError, OperationalError, ProgrammingError):
                pass
        return sorted(permissions)

    def get_departments(self, obj):
        tenant_id = self.get_tenant_id(obj)
        if not tenant_id:
            return []
        try:
            from Platform_Core.models import Department
            return [{'id': department.pk, 'name': department.name, 'code': department.code, 'is_head': department.head_id == obj.pk, 'is_deputy': department.deputy_id == obj.pk} for department in Department.objects.filter(tenant_id=tenant_id, is_active=True).filter(Q(head=obj) | Q(deputy=obj) | Q(members=obj)).distinct()]
        except (ImportError, OperationalError, ProgrammingError):
            return []

    def _profile(self, obj):
        return getattr(obj, "tenant_profile", None)

    def _memberships(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {})
        if "organization_memberships" in prefetched:
            return list(prefetched["organization_memberships"])
        return list(
            obj.organization_memberships.select_related("tenant", "branch").filter(is_active=True).order_by("-is_default", "tenant__name")
        )

    def _active_membership(self, obj):
        memberships = self._memberships(obj)
        for membership in memberships:
            if membership.is_default:
                return membership
        return memberships[0] if memberships else None

    def get_tenant_id(self, obj):
        membership = self._active_membership(obj)
        if membership:
            return membership.tenant_id
        p = self._profile(obj)
        return p.tenant_id if p else None

    def get_organization_id(self, obj):
        return self.get_tenant_id(obj)

    def get_tenant_name(self, obj):
        membership = self._active_membership(obj)
        if membership:
            return membership.tenant.name
        p = self._profile(obj)
        return p.tenant.name if p and p.tenant_id else None

    def get_organization_name(self, obj):
        return self.get_tenant_name(obj)

    def get_branch_id(self, obj):
        membership = self._active_membership(obj)
        if membership and membership.branch_id:
            return membership.branch_id
        p = self._profile(obj)
        return p.branch_id if p else None

    def get_branch_name(self, obj):
        membership = self._active_membership(obj)
        if membership and membership.branch_id:
            return membership.branch.name
        p = self._profile(obj)
        return p.branch.name if p and p.branch_id else None

    def get_branch_ids(self, obj):
        membership = self._active_membership(obj)
        if membership:
            branch_ids = list(membership.branches.values_list("id", flat=True))
            if membership.branch_id and membership.branch_id not in branch_ids:
                branch_ids.insert(0, membership.branch_id)
            return branch_ids
        profile = self._profile(obj)
        return [profile.branch_id] if profile and profile.branch_id else []

    def get_assigned_branches(self, obj):
        membership = self._active_membership(obj)
        if membership:
            branches = list(membership.branches.order_by("name").values("id", "name"))
            if membership.branch_id and not any(branch["id"] == membership.branch_id for branch in branches):
                branches.insert(0, {"id": membership.branch_id, "name": membership.branch.name})
            return branches
        profile = self._profile(obj)
        return [{"id": profile.branch_id, "name": profile.branch.name}] if profile and profile.branch_id else []

    def get_job_title(self, obj):
        membership = self._active_membership(obj)
        if membership and membership.job_title:
            return membership.job_title
        p = self._profile(obj)
        return p.job_title if p else ""

    def get_is_tenant_admin(self, obj):
        membership = self._active_membership(obj)
        if membership:
            return membership.is_org_admin
        p = self._profile(obj)
        return p.is_tenant_admin if p else False

    def get_is_org_admin(self, obj):
        return self.get_is_tenant_admin(obj)

    def get_memberships(self, obj):
        return OrganizationMembershipSerializer(self._memberships(obj), many=True).data

    def get_active_membership_id(self, obj):
        membership = self._active_membership(obj)
        return membership.id if membership else None

    def get_active_role(self, obj):
        membership = self._active_membership(obj)
        if membership:
            active_name = membership.effective_role_group_name()
            if active_name:
                return active_name
            return membership.role
        return "system_admin" if self.get_is_tenant_admin(obj) else None

    def get_active_role_group_name(self, obj):
        membership = self._active_membership(obj)
        return membership.effective_role_group_name() if membership else ""

    def get_available_roles(self, obj):
        membership = self._active_membership(obj)
        tenant_id = self.get_tenant_id(obj)
        roles = []
        if membership:
            assignments = membership.branch_role_assignments.filter(is_active=True).select_related('branch', 'role_group')
            if assignments.exists():
                roles = [{'id': a.role_group_id, 'assignment_id': a.id, 'name': a.role_group.name, 'display_name': display_role_name(a.role_group.name, tenant_id), 'branch_id': a.branch_id, 'branch_name': a.branch.name} for a in assignments]
        if not roles:
            roles = [{'id': group.pk, 'name': group.name, 'display_name': display_role_name(group.name, tenant_id)} for group in self._workspace_groups(obj).order_by('name')]
        if membership and membership.is_org_admin:
            admin = Group.objects.filter(name='Tenant Admin').first()
            if admin and not any(role['id'] == admin.pk for role in roles):
                roles.append({'id': admin.pk, 'name': admin.name, 'display_name': 'Organization Administrator'})
        return roles

    def get_session_timeout_minutes(self, obj):
        tenant_id = self.get_tenant_id(obj)
        if not tenant_id:
            return 30
        return TenantSettings.objects.filter(tenant_id=tenant_id).values_list(
            "session_timeout_minutes", flat=True
        ).first() or 30


class TokenLoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    # A tenant login URL (/login/<tenant-code>) must select that organization
    # for the authenticated session.  Without this field the API fell back to
    # whichever membership happened to be marked default.
    tenant_code = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True)
    active_role_id = serializers.IntegerField(required=False, min_value=1)

    def _bootstrap_membership_from_legacy_profile(self, user):
        profile = getattr(user, "tenant_profile", None)
        tenant = getattr(profile, "tenant", None)
        if not user or tenant is None:
            return
        if OrganizationMembership.objects.filter(user=user, tenant=tenant).exists():
            return

        with transaction.atomic():
            has_default = OrganizationMembership.objects.filter(user=user, is_active=True, is_default=True).exists()
            OrganizationMembership.objects.create(
                user=user,
                tenant=tenant,
                branch=getattr(profile, "branch", None),
                role="system_admin" if getattr(profile, "is_tenant_admin", False) else "member",
                role_group_name="Tenant Admin" if getattr(profile, "is_tenant_admin", False) else "",
                is_org_admin=bool(getattr(profile, "is_tenant_admin", False)),
                is_default=not has_default,
                is_active=True,
                job_title=getattr(profile, "job_title", "") or "",
            )

    def _select_organization(self, user, tenant_code):
        """Make an allowed organization the user's current ERP context.

        The ERP still has a number of legacy endpoints which resolve tenant
        scope from ``TenantUserProfile``.  Keep that profile in sync with the
        selected organization while the membership's default flag remains the
        single source of truth for the current context.
        """
        # Do not join the nullable branch relation in a row-locking query:
        # PostgreSQL cannot apply FOR UPDATE to the nullable side of that
        # outer join. Related tenant/branch values are loaded lazily below.
        memberships = OrganizationMembership.objects.select_for_update().filter(
            user=user, is_active=True
        )
        membership = None
        if tenant_code:
            tenant = Tenant.objects.filter(code__iexact=tenant_code).first()
            if tenant is None or not tenant.is_active:
                raise serializers.ValidationError({
                    "tenant_code": "This organization is unavailable. Contact your administrator if you need access."
                })
            membership = memberships.filter(tenant=tenant).first()
            if membership is None:
                raise serializers.ValidationError({
                    "tenant_code": "Your account is not assigned to this organization. Ask an organization administrator to invite you."
                })
        else:
            membership = memberships.order_by("-is_default", "tenant__name").first()

        if membership is None:
            return None
        if not membership.tenant.is_active:
            raise serializers.ValidationError(
                "Your organization's account has been suspended. Please contact your platform administrator."
            )

        memberships.exclude(pk=membership.pk).filter(is_default=True).update(is_default=False)
        if not membership.is_default:
            membership.is_default = True
            membership.save(update_fields=["is_default", "updated_at"])

        # A role can be removed or renamed after a user has selected it. Do
        # not let that stale value make every permission check fail on the
        # next login; retain only a role the member is still assigned.
        assigned_role_names = set(user.groups.values_list("name", flat=True))
        selected_role_name = membership.effective_role_group_name()
        if selected_role_name and selected_role_name not in assigned_role_names:
            fallback_role_name = (membership.role_group_name or "").strip()
            if fallback_role_name not in assigned_role_names:
                fallback_role_name = next(
                    (
                        assignment.role_group.name
                        for assignment in membership.branch_role_assignments.filter(is_active=True).select_related("role_group")
                        if assignment.role_group.name in assigned_role_names
                    ),
                    "",
                )
            membership.active_role_group_name = fallback_role_name
            membership.save(update_fields=["active_role_group_name", "updated_at"])

        profile, _ = TenantUserProfile.objects.get_or_create(user=user)
        profile.tenant = membership.tenant
        profile.branch = membership.branch
        profile.is_tenant_admin = membership.is_org_admin
        profile.job_title = membership.job_title or ""
        profile.save(update_fields=["tenant", "branch", "is_tenant_admin", "job_title", "updated_at"])
        # _bootstrap_membership_from_legacy_profile may already have populated
        # the reverse one-to-one cache with the previous organization.
        user._state.fields_cache.pop("tenant_profile", None)
        return membership

    def validate(self, attrs):
        request = self.context.get("request")
        username = (attrs.get("username") or "").strip()
        password = attrs.get("password")
        user = authenticate(request=request, username=username, password=password)
        if not user and "@" in username:
            matched_user = User.objects.filter(email__iexact=username).order_by("id").first()
            if matched_user:
                user = authenticate(request=request, username=matched_user.username, password=password)
        if not user:
            log_business_event(
                event_group="security",
                event_type="request",
                note=f"Failed login attempt for username '{username}'.",
                metadata={"username": username, "path": getattr(request, "path", "")},
                status="failed",
            )
            raise serializers.ValidationError("Invalid username or password.")
        if not user.is_active:
            raise serializers.ValidationError("This user account is inactive.")
        self._bootstrap_membership_from_legacy_profile(user)
        try:
            with transaction.atomic():
                membership = self._select_organization(user, (attrs.get("tenant_code") or "").strip())
        except serializers.ValidationError:
            requested_tenant = Tenant.objects.filter(code__iexact=(attrs.get("tenant_code") or "").strip()).first()
            log_business_event(
                event_group="security",
                event_type="request",
                tenant=requested_tenant,
                actor=user,
                note="Blocked login because the selected organization is unavailable or not assigned to the user.",
                metadata={"username": username, "path": getattr(request, "path", "")},
                status="failed",
            )
            raise
        requested_role_id = attrs.get("active_role_id")
        if requested_role_id:
            role = user.groups.filter(pk=requested_role_id).first()
            if role is None:
                raise serializers.ValidationError({"active_role_id": "Choose one of your assigned roles."})
            if membership:
                membership.active_role_group_name = role.name
                membership.save(update_fields=["active_role_group_name", "updated_at"])
        attrs["user"] = user
        return attrs


class LicenseActivationSerializer(serializers.Serializer):
    subscription_id = serializers.PrimaryKeyRelatedField(
        source="subscription",
        queryset=TenantSubscription.objects.all(),
        required=False,
        allow_null=True,
    )
    expiry_date = serializers.DateTimeField(required=False, allow_null=True)
    seats = serializers.IntegerField(required=False, min_value=1)
    device_limit = serializers.IntegerField(required=False, min_value=1)
    notes = serializers.CharField(required=False, allow_blank=True)


class LicenseValidationSerializer(serializers.Serializer):
    mark_validated = serializers.BooleanField(required=False, default=True)


class SubscriptionModuleSyncSerializer(serializers.Serializer):
    sync_existing = serializers.BooleanField(required=False, default=True)


class WorkspaceMenuItemSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkspaceMenuItem
        fields = ("id", "key", "title", "route_path", "api_path", "sort_order", "is_active")


class WorkspaceMenuItemSerializer(serializers.ModelSerializer):
    section = serializers.SerializerMethodField(read_only=True)
    section_id = serializers.PrimaryKeyRelatedField(source="section", queryset=WorkspaceMenuSection.objects.all(), write_only=True)
    required_module = ModuleDefinitionSerializer(read_only=True)
    required_module_id = serializers.PrimaryKeyRelatedField(
        source="required_module",
        queryset=ModuleDefinition.objects.all(),
        write_only=True,
        allow_null=True,
        required=False,
    )

    class Meta:
        model = WorkspaceMenuItem
        fields = (
            "id",
            "section",
            "section_id",
            "key",
            "title",
            "icon",
            "description",
            "route_path",
            "api_path",
            "badge_text",
            "required_permission",
            "required_module",
            "required_module_id",
            "sort_order",
            "is_active",
            "is_external",
            "metadata",
            "created_at",
            "updated_at",
        )

    def get_section(self, obj):
        return {
            "id": obj.section_id,
            "key": obj.section.key,
            "title": obj.section.title,
        }


class WorkspaceMenuSectionSerializer(serializers.ModelSerializer):
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(
        source="module",
        queryset=ModuleDefinition.objects.all(),
        write_only=True,
        allow_null=True,
        required=False,
    )
    items = WorkspaceMenuItemSummarySerializer(many=True, read_only=True)

    class Meta:
        model = WorkspaceMenuSection
        fields = (
            "id",
            "key",
            "title",
            "icon",
            "description",
            "module",
            "module_id",
            "sort_order",
            "is_active",
            "is_system",
            "metadata",
            "items",
            "created_at",
            "updated_at",
        )


class WorkspaceRoleMenuItemSerializer(serializers.ModelSerializer):
    group = GroupSummarySerializer(read_only=True)
    group_id = serializers.PrimaryKeyRelatedField(source="group", queryset=Group.objects.all(), write_only=True)
    menu_item = WorkspaceMenuItemSummarySerializer(read_only=True)
    menu_item_id = serializers.PrimaryKeyRelatedField(
        source="menu_item",
        queryset=WorkspaceMenuItem.objects.all(),
        write_only=True,
    )

    class Meta:
        model = WorkspaceRoleMenuItem
        fields = (
            "id",
            "group",
            "group_id",
            "menu_item",
            "menu_item_id",
            "can_view",
            "created_at",
            "updated_at",
        )


class UserRoleAssignmentSerializer(serializers.Serializer):
    group_ids = serializers.PrimaryKeyRelatedField(queryset=Group.objects.all(), many=True)
    replace_existing = serializers.BooleanField(required=False, default=True)


class AuditEventLogSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = AuditEventLog
        fields = (
            "id",
            "tenant",
            "tenant_name",
            "branch",
            "branch_name",
            "actor",
            "actor_name",
            "event_group",
            "event_type",
            "status",
            "model_label",
            "object_pk",
            "object_repr",
            "changes",
            "previous_values",
            "current_values",
            "note",
            "metadata",
            "created_at",
            "updated_at",
        )

    def get_actor_name(self, obj):
        if obj.actor is not None:
            return obj.actor.get_full_name() or obj.actor.username
        metadata = obj.metadata or {}
        return metadata.get("actor_name") or metadata.get("actor_username") or None


class AuditAccessLogSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = AuditAccessLog
        fields = (
            "id",
            "tenant",
            "tenant_name",
            "branch",
            "branch_name",
            "actor",
            "actor_name",
            "event_group",
            "event_type",
            "request_method",
            "request_path",
            "query_params",
            "status_code",
            "remote_addr",
            "user_agent",
            "metadata",
            "created_at",
            "updated_at",
        )

    def get_actor_name(self, obj):
        if obj.actor is not None:
            return obj.actor.get_full_name() or obj.actor.username
        metadata = obj.metadata or {}
        return metadata.get("actor_name") or metadata.get("actor_username") or None


class WorkflowStepDefinitionSerializer(serializers.ModelSerializer):
    approval_group_name = serializers.CharField(source="approval_group.name", read_only=True)

    class Meta:
        model = WorkflowStepDefinition
        fields = (
            "id",
            "workflow",
            "name",
            "step_order",
            "action_type",
            "approval_group",
            "approval_group_name",
            "min_amount",
            "max_amount",
            "cost_center",
            "notify_dashboard",
            "allow_quick_action",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )


class WorkflowEntityBindingSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkflowEntityBinding
        fields = (
            "id",
            "workflow",
            "module_slug",
            "entity_type",
            "entity_label",
            "route_path",
            "api_base_path",
            "trigger_events",
            "is_primary",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )


class WorkflowNodeDefinitionSerializer(serializers.ModelSerializer):
    approval_group_name = serializers.CharField(source="approval_group.name", read_only=True)
    assigned_user_name = serializers.SerializerMethodField()

    class Meta:
        model = WorkflowNodeDefinition
        fields = (
            "id",
            "workflow",
            "code",
            "name",
            "node_type",
            "step_order",
            "is_initial",
            "approval_group",
            "approval_group_name",
            "approval_mode",
            "required_approvals",
            "assigned_user",
            "assigned_user_name",
            "min_amount",
            "max_amount",
            "cost_center",
            "entry_action",
            "exit_action",
            "notify_dashboard",
            "allow_quick_action",
            "sla_hours",
            "position_x",
            "position_y",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )

    def get_assigned_user_name(self, obj):
        if obj.assigned_user:
            return obj.assigned_user.get_full_name() or obj.assigned_user.username
        return None


class WorkflowTransitionDefinitionSerializer(serializers.ModelSerializer):
    from_node_name = serializers.CharField(source="from_node.name", read_only=True)
    to_node_name = serializers.CharField(source="to_node.name", read_only=True)

    class Meta:
        model = WorkflowTransitionDefinition
        fields = (
            "id",
            "workflow",
            "from_node",
            "from_node_name",
            "to_node",
            "to_node_name",
            "name",
            "transition_key",
            "decision",
            "priority",
            "is_default",
            "condition_field",
            "condition_operator",
            "condition_value",
            "is_active",
            "metadata",
            "created_at",
            "updated_at",
        )


class WorkflowDefinitionSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    tenant_id = serializers.PrimaryKeyRelatedField(source="tenant", queryset=Tenant.objects.all(), write_only=True, required=False)
    module = ModuleDefinitionSerializer(read_only=True)
    module_id = serializers.PrimaryKeyRelatedField(
        source="module",
        queryset=ModuleDefinition.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )
    steps = WorkflowStepDefinitionSerializer(many=True, read_only=True)
    entity_bindings = WorkflowEntityBindingSerializer(many=True, read_only=True)
    nodes = WorkflowNodeDefinitionSerializer(many=True, read_only=True)
    transitions = WorkflowTransitionDefinitionSerializer(many=True, read_only=True)
    version = serializers.ReadOnlyField()

    class Meta:
        model = WorkflowDefinition
        validators = []
        fields = (
            "id",
            "tenant",
            "tenant_id",
            "module",
            "module_id",
            "code",
            "name",
            "entity_type",
            "scope",
            "trigger_event",
            "description",
            "status",
            "version_major",
            "version_minor",
            "version",
            "revision_of",
            "effective_from",
            "published_at",
            "archived_at",
            "is_active",
            "allow_dashboard_quick_actions",
            "metadata",
            "steps",
            "entity_bindings",
            "nodes",
            "transitions",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        if attrs.get("tenant") is not None:
            return attrs

        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        profile = getattr(user, "tenant_profile", None) if user else None
        tenant = getattr(profile, "tenant", None)
        if tenant is not None:
            attrs["tenant"] = tenant
        return attrs


class WorkflowInboxItemSerializer(serializers.ModelSerializer):
    tenant = TenantSummarySerializer(read_only=True)
    workflow_name = serializers.CharField(source="workflow.name", read_only=True)
    assigned_group_name = serializers.SerializerMethodField()
    assigned_user_name = serializers.SerializerMethodField()
    acted_by_name = serializers.SerializerMethodField()

    class Meta:
        model = WorkflowInboxItem
        fields = (
            "id",
            "tenant",
            "workflow",
            "workflow_name",
            "step_definition",
            "node_definition",
            "module_slug",
            "entity_type",
            "entity_id",
            "reference",
            "title",
            "detail",
            "route_path",
            "action_url",
            "status",
            "assigned_group",
            "assigned_group_name",
            "assigned_user",
            "assigned_user_name",
            "acted_by",
            "acted_by_name",
            "acted_at",
            "deferred_until",
            "defer_reason",
            "quick_actions",
            "metadata",
            "created_at",
            "updated_at",
        )

    def get_assigned_user_name(self, obj):
        if obj.assigned_user:
            return obj.assigned_user.get_full_name() or obj.assigned_user.username
        return None

    def get_assigned_group_name(self, obj):
        # Tenant-scoped group names are internal identifiers such as
        # ``tenant:2:Supervisor``; workflow users should see only the role.
        if obj.assigned_group:
            return display_role_name(obj.assigned_group.name, obj.tenant_id)
        return None

    def get_acted_by_name(self, obj):
        if obj.acted_by:
            return obj.acted_by.get_full_name() or obj.acted_by.username
        return None
