from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from Platform_API.modules.mixins import apply_tenant_filter, has_active_permission, tenant_or_403
from Platform_Core.models import OrganizationMembership
from .models import Document


def is_admin(user):
    tenant = tenant_or_403(user)
    return user.is_superuser or OrganizationMembership.objects.filter(user=user, tenant=tenant, is_active=True, is_org_admin=True).exists()


def require(user, codename):
    tenant_or_403(user)
    if not has_active_permission(user, f"SL_Records.{codename}"):
        raise PermissionDenied("Your active role does not have permission for this records action.")


def can_view_classified(user, expected_tenant=None):
    """Require the permission on the selected role, including for administrators."""
    if not user.is_active:
        return False
    tenant = tenant_or_403(user)
    if tenant is None or (expected_tenant is not None and tenant.pk != expected_tenant.pk):
        return False
    membership = OrganizationMembership.objects.filter(user=user, tenant=tenant, is_active=True).first()
    if not membership:
        return False
    role = membership.effective_role_group_name()
    if not role:
        return False
    prefix = f"tenant:{tenant.pk}:"
    return user.groups.filter(Q(name__startswith=prefix) | ~Q(name__startswith="tenant:"), name=role,
        permissions__content_type__app_label="SL_Records", permissions__codename="view_classified_document").exists()


def project_links(user):
    from SL_ERP.product import includes_app
    if not includes_app("SL_Projects"):
        return Q(pk__in=[])
    from Platform_API.modules.projects.views import _has_permission, _project_scope, _task_scope
    projects, tasks = [], []
    if any(_has_permission(user, p) for p in ("view_project", "view_projecttask", "view_own_projecttask", "view_all_projecttask")):
        projects = _project_scope(user).values("pk")
    if any(_has_permission(user, p) for p in ("view_projecttask", "view_own_projecttask", "view_all_projecttask")):
        tasks = _task_scope(user).values("pk")
    # A task attachment must pass the task scope, even when its project is visible.
    return Q(links__task_id__in=tasks) | Q(links__task__isnull=True, links__project_id__in=projects)


def visible_documents(user):
    qs = apply_tenant_filter(Document.objects.all(), user)
    classified = can_view_classified(user)
    if is_admin(user):
        return qs if classified else qs.filter(role_restricted=False)
    personal = Q(owner=user) | Q(custodian=user) | Q(access_grants__user=user)
    from Platform_Core.models import WorkflowInboxItem
    from Platform_API.modules.platform.views import _active_workflow_group_ids
    assignments = WorkflowInboxItem.objects.filter(tenant=tenant_or_403(user), module_slug="records", entity_type="document", status__in=["pending", "deferred"]).filter(
        Q(assigned_user=user) | Q(assigned_user__isnull=True, assigned_group_id__in=_active_workflow_group_ids(user)))
    personal |= Q(pk__in=assignments.values("entity_id"))
    readable = personal | (Q(project_access_only=True, confidentiality="internal") & project_links(user))
    if has_active_permission(user, "SL_Records.view_document"):
        shared = Q(project_access_only=False, confidentiality="internal")
        membership = OrganizationMembership.objects.filter(user=user, is_active=True).order_by("-is_default", "tenant__name").first()
        if membership and membership.branch_id:
            shared &= Q(branch_id=membership.branch_id) | Q(branch__isnull=True)
        readable |= shared
    return qs.filter(readable | Q(role_restricted=True) if classified else readable & Q(role_restricted=False)).distinct()


def can_edit(user, document):
    if document.role_restricted and not can_view_classified(user):
        return False
    if is_admin(user):
        return True
    return has_active_permission(user, "SL_Records.change_document") and (
        document.owner_id == user.pk or document.custodian_id == user.pk
        or document.access_grants.filter(user=user, can_edit=True).exists()
    )


def restrict_classified_workflow_items(qs, user):
    try:
        visible = visible_documents(user).values("pk")
    except PermissionDenied:
        visible = Document.objects.none().values("pk")
    protected = Document.objects.filter(role_restricted=True).exclude(pk__in=visible)
    return qs.exclude(module_slug="records", entity_type="document", entity_id__in=protected.values("pk"))


def require_edit(user, document):
    if not can_edit(user, document):
        raise PermissionDenied("Only a document owner, custodian or authorized editor can change this document.")
