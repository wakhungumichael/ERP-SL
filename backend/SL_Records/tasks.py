from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from Platform_Core.models import OrganizationMembership, SystemNotification, WorkflowInboxItem
from .models import Document, RegistryEntry


@shared_task
def index_records():
    from .indexing import index_pending
    return index_pending()


@shared_task
def send_records_reminders():
    today = timezone.localdate()
    sent = 0
    targets = []
    for entry in RegistryEntry.objects.filter(completed_at__isnull=True, due_date__lte=today).exclude(document__record_status="disposed").select_related("document"):
        targets.append((entry.document, entry.assigned_to_id or entry.document.custodian_id or entry.document.owner_id, "correspondence", "Correspondence response is due."))
    for document in Document.objects.filter(Q(retention_due__lte=today) | Q(review_date__lte=today)).exclude(record_status="disposed"):
        targets.append((document, document.custodian_id or document.owner_id, "review", "Review or retention action is due. Legal holds and disposition approvals remain in force."))
    for document, recipient, kind, message in targets:
        membership = OrganizationMembership.objects.select_related("user").filter(tenant=document.tenant, user_id=recipient, is_active=True).first()
        if not membership:
            continue
        if document.role_restricted:
            from .access import can_view_classified
            if not can_view_classified(membership.user, document.tenant):
                continue
        _, created = SystemNotification.objects.get_or_create(
            tenant=document.tenant, recipient_id=recipient, source_type=f"records_{kind}_{today}", source_id=document.pk,
            defaults={"category": "reminder", "title": "Classified record action" if document.role_restricted else f"Records action: {document.reference}", "message": "A classified record needs attention." if document.role_restricted else message, "route_path": f"/records/{document.pk}"},
        )
        sent += int(created)
    from datetime import timedelta
    for item in WorkflowInboxItem.objects.filter(module_slug="records", entity_type="document", status="pending", node_definition__sla_hours__gt=0).select_related("node_definition"):
        if item.created_at + timedelta(hours=item.node_definition.sla_hours) > timezone.now():
            continue
        document = Document.objects.filter(pk=item.entity_id, tenant=item.tenant).first()
        if not document:
            continue
        recipients = set(OrganizationMembership.objects.filter(tenant=item.tenant, is_active=True, is_org_admin=True).values_list("user_id", flat=True))
        recipients.update((item.metadata or {}).get("records_approvers", []))
        for recipient in recipients:
            if document.role_restricted:
                from .access import can_view_classified
                member = OrganizationMembership.objects.select_related("user").filter(tenant=document.tenant, user_id=recipient, is_active=True).first()
                if not member or not can_view_classified(member.user, document.tenant):
                    continue
            _, created = SystemNotification.objects.get_or_create(tenant=item.tenant, recipient_id=recipient, source_type=f"records_escalation_{today}", source_id=item.pk,
                defaults={"category": "reminder", "title": "Overdue classified review" if document.role_restricted else f"Overdue records approval: {item.reference}", "message": "The configured review time has expired. Please follow up with the assigned approvers.", "route_path": "/workflows/approvals"})
            sent += int(created)
    return sent
