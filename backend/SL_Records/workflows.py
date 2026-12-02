"""Version-pinned approvals using the ERP's existing workflow definitions and inbox."""
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from Platform_Core.models import OrganizationMembership


def approval_metadata(node, tenant, classified=False):
    if classified:
        from .access import can_view_classified
        if node.assigned_user_id:
            if not can_view_classified(node.assigned_user, tenant):
                raise ValidationError("The assigned reviewer must select a role with classified document permission.")
        elif not node.approval_group_id or not node.approval_group.permissions.filter(content_type__app_label="SL_Records", codename="view_classified_document").exists():
            raise ValidationError("The reviewer role must have classified document permission.")
    if node.assigned_user_id:
        approvers = [node.assigned_user_id]
    elif node.approval_group_id:
        approvers = list(OrganizationMembership.objects.filter(tenant=tenant, is_active=True, user__is_active=True,
            user__groups=node.approval_group).values_list("user_id", flat=True).distinct())
    else:
        raise ValidationError("A records review node needs an assigned user or group.")
    if not approvers or not OrganizationMembership.objects.filter(tenant=tenant, is_active=True, user__is_active=True, user_id__in=approvers).exists():
        raise ValidationError("This records node has no active organization approvers.")
    required = len(approvers) if node.approval_mode == "all_members" else node.required_approvals if node.approval_mode == "quorum" else 1
    if required < 1 or required > len(approvers):
        raise ValidationError("The required approval count exceeds the available organization approvers.")
    return {"records_approvers": approvers, "records_required": required, "records_votes": []}


def record_vote(item, user, comment):
    """Return True when a quorum has been reached; a user may vote once per inbox node."""
    metadata = dict(item.metadata or {})
    if user.pk not in metadata.get("records_approvers", []) and not user.is_superuser:
        raise ValidationError("You were not an eligible approver when this review stage began.")
    votes = list(metadata.get("records_votes", []))
    if any(v["user_id"] == user.pk for v in votes):
        raise ValidationError("Your approval for this review stage is already recorded.")
    votes.append({"user_id": user.pk, "comment": comment, "at": timezone.now().isoformat()})
    metadata["records_votes"] = votes
    item.metadata = metadata
    return len(votes) >= metadata.get("records_required", 1)
