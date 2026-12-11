"""Only installed adapters may participate in the shared workflow engine."""
from django.conf import settings
from SL_ERP.product import includes_app


def restrict_items(qs, user):
    if settings.SL_PRODUCT_PROFILE != "erp":
        qs = qs.filter(module_slug__in=settings.SL_PRODUCT_MODULES)
    if includes_app("SL_Procurement"):
        from Platform_API.modules.procurement.configuration import restrict_workflow_items
        qs = restrict_workflow_items(qs, user)
    if includes_app("SL_Budgeting"):
        from Platform_API.modules.budgeting.planning import restrict_planning_items
        qs = restrict_planning_items(qs, user)
    if includes_app("SL_Records"):
        from SL_Records.access import restrict_classified_workflow_items
        qs = restrict_classified_workflow_items(qs, user)
    if includes_app("SL_SIEM"):
        from SL_SIEM.workflows import restrict_items as restrict_siem_items
        qs = restrict_siem_items(qs, user)
    return qs


def planning_allows(item, user, *, review=False):
    if not includes_app("SL_Budgeting"):
        return True
    from Platform_API.modules.budgeting.planning import planning_can_review, planning_can_view
    return (planning_can_review if review else planning_can_view)(item, user)
