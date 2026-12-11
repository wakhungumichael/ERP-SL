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


def filter_work_links(rows, user):
    """Show linked work only when every referenced item is visible to the user."""
    from types import SimpleNamespace
    from Platform_API.modules.records.experience_views import choice_queryset
    from SL_ERP.product import includes_app
    tenant = tenant_or_403(user)
    request = SimpleNamespace(user=user)
    allowed = {}
    for kind in ("project", "task", "milestone", "issue"):
        ids = {row.get(f"{kind}_id") for row in rows if isinstance(row, dict) and isinstance(row.get(f"{kind}_id"), int) and not isinstance(row.get(f"{kind}_id"), bool)}
        installed = includes_app("SL_Ticketing" if kind == "issue" else "SL_Projects")
        allowed[kind] = set(choice_queryset(request, tenant, kind).filter(pk__in=ids).values_list("pk", flat=True)) if ids and installed else set()
    return [row for row in rows if isinstance(row, dict) and all(
        row.get(f"{kind}_id") is None or (isinstance(row.get(f"{kind}_id"), int) and not isinstance(row.get(f"{kind}_id"), bool) and row.get(f"{kind}_id") in allowed[kind])
        for kind in ("project", "task", "milestone", "issue")
    )]


def filter_event_document_references(rows, user):
    """Filter record references in returned snapshots without changing audit storage."""
    candidates = set()
    links = [link for row in rows if isinstance(row.get("snapshot"), dict) and isinstance(row["snapshot"].get("links"), list) for link in row["snapshot"]["links"]]
    visible_link_ids = {id(link) for link in filter_work_links(links, user)} if links else set()
    for row in rows:
        snapshot = row.get("snapshot")
        if not isinstance(snapshot, dict):
            continue
        related = snapshot.get("related_documents")
        if isinstance(related, list):
            candidates.update(pk for pk in related if isinstance(pk, int) and not isinstance(pk, bool))
        parent = snapshot.get("parent")
        if isinstance(parent, int) and not isinstance(parent, bool):
            candidates.add(parent)
        registry = snapshot.get("registry")
        response = registry.get("response_document") if isinstance(registry, dict) else None
        if isinstance(response, int) and not isinstance(response, bool):
            candidates.add(response)
    allowed = set(visible_documents(user).filter(pk__in=candidates).values_list("pk", flat=True)) if candidates else set()
    for row in rows:
        if not isinstance(row.get("snapshot"), dict):
            continue
        snapshot = row["snapshot"].copy()
        if isinstance(snapshot.get("related_documents"), list):
            snapshot["related_documents"] = [pk for pk in snapshot["related_documents"] if isinstance(pk, int) and not isinstance(pk, bool) and pk in allowed]
        if isinstance(snapshot.get("links"), list):
            snapshot["links"] = [link for link in snapshot["links"] if id(link) in visible_link_ids]
        if snapshot.get("parent") and snapshot["parent"] not in allowed:
            snapshot["parent"] = None
        registry = snapshot.get("registry")
        if isinstance(registry, dict) and registry.get("response_document") and registry["response_document"] not in allowed:
            snapshot["registry"] = {**registry, "response_document": None}
        row["snapshot"] = snapshot
    return rows
