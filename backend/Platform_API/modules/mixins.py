# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
"""
Shared DRF mixins for Platform_API module views.
"""
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from Platform_Core.models import OrganizationMembership
from django.db.models import Q


class ModuleAPIViewMixin:
    """Base mixin for all Platform API module views."""
    permission_classes = [IsAuthenticated]


class _NoTenantAccess:
    """Sentinel for authenticated users with no active organization access."""


NO_TENANT_ACCESS = _NoTenantAccess()


def resolve_user_tenant(user):
    """
    Resolve the user's active tenant from organization membership first,
    falling back to the legacy tenant profile during migration.

    Returns:
      None               -> superuser/global access
      Tenant instance    -> scoped tenant
      NO_TENANT_ACCESS   -> authenticated but not linked to an active tenant
    """
    if not getattr(user, "is_authenticated", False):
        return NO_TENANT_ACCESS
    try:
        membership = (
            OrganizationMembership.objects.select_related("tenant")
            .filter(user=user, is_active=True)
            .order_by("-is_default", "tenant__name")
            .first()
        )
        if membership and membership.tenant:
            return membership.tenant
    except Exception:
        pass

    try:
        profile = user.tenant_profile
        if profile and profile.tenant:
            return profile.tenant
    except Exception:
        pass

    if getattr(user, "is_superuser", False):
        return None

    return NO_TENANT_ACCESS


def apply_tenant_filter(qs, user, filter_field="tenant"):
    resolved = resolve_user_tenant(user)
    if resolved is None:
        return qs
    if resolved is NO_TENANT_ACCESS:
        return qs.none()
    return qs.filter(**{filter_field: resolved})


def tenant_or_403(user, message="No organization linked to this account."):
    resolved = resolve_user_tenant(user)
    if resolved is NO_TENANT_ACCESS:
        raise PermissionDenied(message)
    return resolved


def has_active_permission(user, permission):
    """Check permissions in the active organization and selected role."""
    if not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    membership = OrganizationMembership.objects.filter(user=user, is_active=True).order_by('-is_default', 'tenant__name').first()
    if membership and membership.is_org_admin:
        return True
    app, codename = permission.split('.', 1)
    if membership:
        prefix = f'tenant:{membership.tenant_id}:'
        groups = user.groups.filter(Q(name__startswith=prefix) | ~Q(name__startswith='tenant:')).exclude(name__in=['Tenant Admin', 'Platform Admin', 'Superadmin', 'Super Admin'])
        role = membership.effective_role_group_name()
        if role:
            return groups.filter(name=role, permissions__content_type__app_label=app, permissions__codename=codename).exists()
        return groups.filter(permissions__content_type__app_label=app, permissions__codename=codename).exists() or user.user_permissions.filter(content_type__app_label=app, codename=codename).exists()
    return user.has_perm(permission)


def require_workspace_permission(user, codename):
    """Require a dashboard/overview permission while retaining administrator access."""
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return
    if OrganizationMembership.objects.filter(user=user, is_active=True, is_org_admin=True).exists():
        return
    try:
        profile = user.tenant_profile
        if profile and profile.is_tenant_admin:
            return
    except Exception:
        pass
    if has_active_permission(user, f"Platform_Core.{codename}"):
        return
    raise PermissionDenied("You do not have permission to view this dashboard.")


def user_belongs_to_tenant(user, tenant):
    if tenant is None:
        return False
    if getattr(user, "is_superuser", False):
        return True

    try:
        if OrganizationMembership.objects.filter(
            user=user,
            tenant=tenant,
            is_active=True,
        ).exists():
            return True
    except Exception:
        pass

    try:
        profile = user.tenant_profile
        return bool(profile and profile.tenant_id == tenant.id)
    except Exception:
        return False


class TenantScopedQuerysetMixin:
    """
    Mixin that automatically scopes querysets to the requesting user's tenant.

    For non-superusers who have a TenantUserProfile, the effective tenant is
    always derived from their profile — any tenant_code query param that does
    not match the user's own tenant results in an empty queryset, preventing
    cross-tenant data leakage.

    Superusers retain the ability to filter by an arbitrary tenant_code param.
    """

    tenant_filter_field: str = "tenant__code"
    branch_filter_field: str = "branch_id"

    def _get_user_tenant_code(self):
        """Return the tenant code from the requesting user's active access path."""
        tenant = resolve_user_tenant(self.request.user)
        if tenant in (None, NO_TENANT_ACCESS):
            return None
        return tenant.code

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        tenant_code_param = self.request.query_params.get("tenant_code")
        branch_id = self.request.query_params.get("branch_id")

        profile_tenant_code = self._get_user_tenant_code()

        if profile_tenant_code and not user.is_superuser:
            # Non-superusers are strictly locked to their own tenant.
            # If the caller explicitly requested a different tenant, return nothing —
            # do not leak any cross-tenant records.
            if tenant_code_param and tenant_code_param != profile_tenant_code:
                return qs.none()

            # Always scope to the user's own tenant regardless of any param.
            try:
                qs = qs.filter(**{self.tenant_filter_field: profile_tenant_code})
            except Exception:
                pass

        elif tenant_code_param:
            # Superuser (or user without a tenant profile): honour the explicit param.
            try:
                qs = qs.filter(**{self.tenant_filter_field: tenant_code_param})
            except Exception:
                pass

        active_branch_id = None
        if not user.is_superuser:
            membership = OrganizationMembership.objects.filter(
                user=user, is_active=True
            ).order_by("-is_default", "tenant__name").first()
            if membership and membership.branch_role_assignments.filter(is_active=True).exists():
                active_branch_id = membership.branch_id

        if active_branch_id and branch_id and str(branch_id) != str(active_branch_id):
            return qs.none()
        effective_branch_id = branch_id or active_branch_id
        if effective_branch_id:
            # If a view has no branch field the harmless exception preserves
            # tenant-level reference data while branch-aware records follow
            # the user's selected branch-and-role workspace context.
            try:
                qs = qs.filter(**{self.branch_filter_field: effective_branch_id})
            except Exception:
                pass

        return qs
