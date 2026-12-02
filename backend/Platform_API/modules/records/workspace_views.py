"""Personal records dashboard using existing document and workflow permissions."""
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from Platform_Core.models import WorkflowInboxItem
from Platform_API.modules.platform.views import _active_workflow_group_ids, _workflow_actor_can_action
from SL_Records.access import require, visible_documents
from .views import RecordsAPIView


class WorkspaceAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        today = timezone.localdate()
        documents = visible_documents(request.user).exclude(record_status="disposed")
        drafts = documents.filter(owner=request.user, record_status="draft")
        editable_drafts = drafts.exclude(workflow_status="in_progress")
        assigned = documents.filter(registry__assigned_to=request.user, registry__completed_at__isnull=True)
        overdue = assigned.filter(registry__due_date__lt=today)
        items = WorkflowInboxItem.objects.filter(
            tenant=self.tenant, module_slug="records", entity_type="document", status="pending",
            entity_id__in=documents.values("pk"),
        ).filter(Q(assigned_user=request.user) | Q(assigned_user__isnull=True, assigned_group_id__in=_active_workflow_group_ids(request.user)))
        # A multi-vote stage remains pending after a user's vote. Do not ask
        # that user to approve it twice or expose an ineligible snapshot task.
        approvals = []
        for item in items.select_related("assigned_group", "assigned_user"):
            metadata = item.metadata or {}
            if (not _workflow_actor_can_action(item, request.user)
                or ("records_approvers" in metadata and request.user.pk not in metadata["records_approvers"] and not request.user.is_superuser)
                or any(v.get("user_id") == request.user.pk for v in metadata.get("records_votes", []))):
                continue
            approvals.append(item)
        try:
            page = max(1, int(request.query_params.get("page", 1)))
            limit = min(100, max(1, int(request.query_params.get("page_size", 4))))
        except (ValueError, TypeError):
            raise ValidationError("Choose a valid workspace page.")
        # Only identity, title and task context are returned. Reading a task
        # never approves it or changes its version-pinned workflow evidence.
        tasks = {}
        def add(document, subtitle, when, priority, href=None):
            tasks.setdefault(document.pk, {
                "id": document.pk, "title": document.title, "subtitle": subtitle,
                "date": when.isoformat() if when else None,
                "overdue": subtitle == "Registry assignment" and bool(when and when < today),
                "href": href or f"/records/{document.pk}?return=%2Frecords%2Fhome",
                "priority": priority,
            })
        approval_docs = {d.pk: d for d in documents.filter(pk__in=[i.entity_id for i in approvals])}
        for item in approvals:
            add(approval_docs[item.entity_id], "Approval", timezone.localtime(item.created_at).date(), 1,
                f"/workflows/approvals?item={item.pk}")
        # At most one visible next action per document; bounds apply before
        # materializing document payloads, including large personal queues.
        bound = page * limit
        for document in assigned.select_related("registry").order_by(F("registry__due_date").asc(nulls_last=True), "pk")[:bound]:
            add(document, "Registry assignment", document.registry.due_date,
                0 if document.registry.due_date and document.registry.due_date < today else 2)
        for document in editable_drafts.order_by("-updated_at", "pk")[:bound]:
            add(document, "Complete metadata", document.review_date, 3)
        review = documents.filter(Q(owner=request.user) | Q(custodian=request.user)).filter(
            Q(review_date__lte=today) | Q(retention_due__lte=today)
        ).exclude(pk__in=assigned.values("pk")).exclude(pk__in=drafts.values("pk"))
        for document in review.order_by("review_date", "pk")[:bound]:
            add(document, "Records review", document.review_date or document.retention_due, 4)
        ordered = sorted(tasks.values(), key=lambda t: (t["priority"], t["date"] or "9999", t["id"]))
        # Union count includes overlaps without counting a document twice.
        count = documents.filter(Q(pk__in=editable_drafts.values("pk")) | Q(pk__in=assigned.values("pk")) |
            Q(pk__in=review.values("pk")) | Q(pk__in=approval_docs)).count()
        recent_value = request.query_params.get("recent", "")
        recent_values = recent_value.split(",")
        if len(recent_value) > 512 or len(recent_values) > 20 or any(value and (not value.isascii() or not value.isdigit() or len(value) > 16) for value in recent_values):
            raise ValidationError("Choose valid recent document IDs.")
        ids = list(dict.fromkeys(int(value) for value in recent_values if value))[:20]
        recent = {d.pk: {"id": d.pk, "title": d.title} for d in documents.filter(pk__in=ids)}
        return Response({
            "today": today.isoformat(),
            "counts": {"drafts": drafts.count(), "assigned": assigned.count(), "approvals": len(approvals), "overdue": overdue.count()},
            "attention": ordered[(page - 1) * limit:page * limit], "attention_count": count,
            "recent": [recent[pk] for pk in ids if pk in recent],
        })
