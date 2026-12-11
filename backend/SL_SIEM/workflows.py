"""SIEM response review through the shared ERP inbox, without remote commands."""
import hashlib
import json

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from Platform_Core.models import OrganizationMembership, WorkflowInboxItem, SystemNotification
from Platform_Core.audit import log_business_event
from .models import ResponseApproval, ResponsePlan, ResponseNote
from .report_schedules import membership_permits

ENTITY = 'siem_response_approval'
READ_PERMISSIONS = ('view_responseplan', 'view_incident')


def selected_membership(user):
    return OrganizationMembership.objects.select_related('tenant', 'user').filter(user=user, is_active=True).order_by(
        '-is_default', 'tenant__name').first()


def reviewer_permits(member):
    return (all(membership_permits(member, permission) for permission in (*READ_PERMISSIONS, 'approve_responseplan'))
        and membership_permits(member, 'approve_workflow', app_label='Platform_Core'))


def reviewers(tenant, *, exclude_user=None):
    members = OrganizationMembership.objects.select_related('tenant', 'user').filter(
        tenant=tenant, is_active=True, user__is_active=True).exclude(user=exclude_user).order_by('user__username')[:500]
    return [{'user_id': member.user_id, 'username': member.user.username} for member in members if reviewer_permits(member)]


def restrict_items(qs, user):
    """A core inbox assignment cannot bypass SIEM membership/module/role checks."""
    member = selected_membership(user)
    allowed = qs.none()
    if all(membership_permits(member, permission) for permission in READ_PERMISSIONS):
        allowed = qs.filter(module_slug='siem', entity_type=ENTITY, tenant_id=member.tenant_id,
            siem_response_request__plan__tenant_id=member.tenant_id,
            siem_response_request__id=F('entity_id'))
    return qs.exclude(module_slug='siem') | allowed


def plan_snapshot(plan):
    return {'plan_id': str(plan.pk), 'tenant_id': plan.tenant_id, 'source': 'simulation' if plan.is_synthetic else 'wazuh',
        'incident_id': str(plan.incident_id), 'title': plan.title, 'template': plan.template,
        'template_version': plan.template_version, 'created_by': plan.created_by_id,
        'steps': [{'id': str(task.pk), 'position': task.position, 'title': task.title, 'guidance': task.guidance,
            'owner': task.owner_id, 'owner_name': task.owner.username if task.owner else None,
            'due_date': task.due_date.isoformat() if task.due_date else None}
            for task in plan.tasks.select_related('owner').order_by('position', 'id')]}


def digest(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def require_ready(plan):
    if plan.status != 'draft' or plan.incident.status in ('resolved', 'closed'):
        raise ValidationError('Submit a draft plan for an active investigation.')
    tasks = list(plan.tasks.all())
    if not tasks or any(task.owner_id is None or task.due_date is None for task in tasks):
        raise ValidationError('Assign an owner and due date to every response step before submitting.')
    owner_ids = {task.owner_id for task in tasks}
    active = set(OrganizationMembership.objects.filter(tenant_id=plan.tenant_id, user_id__in=owner_ids,
        is_active=True, user__is_active=True).values_list('user_id', flat=True))
    if owner_ids != active:
        raise ValidationError('Every step owner must still be an active organization member.')


def record_note(plan, actor, action, text):
    ResponseNote.objects.create(tenant_id=plan.tenant_id, is_synthetic=plan.is_synthetic, plan=plan,
        author=actor, action=action, text=text)
    log_business_event(event_group='siem', event_type=f'siem.response.{action}', tenant=plan.tenant,
        actor=actor, obj=plan, note=text)


def submit(plan, actor, reviewer_id, note):
    """Caller holds the plan lock. Submission and assignment are one transaction."""
    member = selected_membership(actor)
    if (not member or member.tenant_id != plan.tenant_id
            or not membership_permits(member, 'change_responseplan')
            or not membership_permits(member, 'forward_workflow', app_label='Platform_Core')):
        raise PermissionDenied('Submitting response plans needs SIEM change and ERP forward-workflow rights.')
    require_ready(plan)
    reviewer = OrganizationMembership.objects.select_related('tenant', 'user').filter(tenant_id=plan.tenant_id,
        user_id=reviewer_id, is_active=True).first()
    if (not reviewer_permits(reviewer) or reviewer_id in (actor.pk, plan.created_by_id)):
        raise ValidationError('Choose another active member with SIEM response approval and ERP workflow approval rights.')
    existing = plan.approval_requests.filter(status='pending').first()
    if existing:
        if existing.reviewer_id != reviewer_id:
            raise ValidationError('Withdraw the pending submission before choosing another reviewer.')
        return existing
    snapshot = plan_snapshot(plan)
    approval = ResponseApproval.objects.create(plan=plan, submitted_by=actor, reviewer_id=reviewer_id,
        snapshot=snapshot, snapshot_sha256=digest(snapshot))
    item = WorkflowInboxItem.objects.create(tenant_id=plan.tenant_id, module_slug='siem', entity_type=ENTITY,
        entity_id=approval.pk, reference=f'SIEM-RESPONSE-{approval.pk}', title=plan.title[:200],
        detail='Review the assigned human response steps and record an independent decision.',
        route_path=f'/siem/response?source={snapshot["source"]}&plan={plan.pk}',
        action_url='/api/platform/workflows/inbox/{id}/action/', assigned_user_id=reviewer_id,
        quick_actions=['approve', 'reject'], metadata={'submitted_by': actor.pk, 'source': snapshot['source'],
            'snapshot_sha256': approval.snapshot_sha256, 'workflow_history': [{'action': 'forwarded',
                'actor': actor.username, 'actor_id': actor.pk, 'comment': note, 'at': timezone.now().isoformat()}]})
    approval.inbox_item = item
    approval.save(update_fields=['inbox_item'])
    SystemNotification.objects.get_or_create(tenant_id=plan.tenant_id, recipient_id=reviewer_id,
        source_type='workflow_inbox', source_id=item.pk, defaults={'category': 'workflow',
            'title': f'Response approval: {item.reference}', 'message': 'A SIEM response plan needs your review.',
            'route_path': '/workflows/approvals'})
    record_note(plan, actor, 'workflow_submitted', note)
    return approval


def locked_request(item):
    approval = ResponseApproval.objects.select_for_update().filter(inbox_item=item, pk=item.entity_id,
        plan__tenant_id=item.tenant_id).first()
    if not approval or item.module_slug != 'siem' or item.entity_type != ENTITY:
        raise PermissionDenied('This SIEM approval is not linked to a valid organization record.')
    plan = ResponsePlan.objects.select_for_update().select_related('incident', 'tenant').get(pk=approval.plan_id)
    return approval, plan


def validate_action(item, actor, decision, comment):
    approval, plan = locked_request(item)
    member = selected_membership(actor)
    if (not member or member.tenant_id != item.tenant_id or not reviewer_permits(member)
            or approval.reviewer_id != actor.pk or actor.pk in (approval.submitted_by_id, plan.created_by_id)):
        raise PermissionDenied('Only the independent assigned reviewer with active SIEM and ERP approval rights can decide.')
    if approval.status != 'pending' or plan.status != 'draft':
        raise ValidationError('This response submission is no longer pending.')
    if not comment or len(comment) > 4000:
        raise ValidationError({'comment': 'Record a decision or review note of 1 to 4,000 characters.'})
    if decision == 'approve':
        require_ready(plan)
        if digest(approval.snapshot) != approval.snapshot_sha256 or digest(plan_snapshot(plan)) != approval.snapshot_sha256:
            raise ValidationError('The response plan changed after submission. Reject it and request a fresh submission.')
    return approval, plan


def sync_workflow(item, decision, actor, comment):
    if decision not in ('reject', 'complete'):
        return
    approval, plan = validate_action(item, actor, 'approve' if decision == 'complete' else 'reject', comment)
    approval.status = 'approved' if decision == 'complete' else 'rejected'
    approval.decided_at = timezone.now()
    approval.save(update_fields=['status', 'decided_at'])
    if decision == 'complete':
        plan.status, plan.approved_by, plan.approved_at = 'approved', actor, approval.decided_at
        plan.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])
    record_note(plan, actor, f'workflow_{approval.status}', comment)


@transaction.atomic
def withdraw(plan, actor, note):
    """Lock inbox first, matching core action order, to avoid an approval race."""
    request = plan.approval_requests.filter(status='pending').first()
    if not request:
        raise ValidationError('This plan has no pending submission to withdraw.')
    item = WorkflowInboxItem.objects.select_for_update().get(pk=request.inbox_item_id)
    approval, locked_plan = locked_request(item)
    member = selected_membership(actor)
    if (not member or member.tenant_id != plan.tenant_id or not membership_permits(member, 'change_responseplan')
            or actor.pk not in (approval.submitted_by_id, plan.created_by_id)):
        raise PermissionDenied('Only the author or submitter with SIEM change rights may withdraw this submission.')
    if approval.status != 'pending' or item.status not in ('pending', 'deferred') or locked_plan.status != 'draft':
        raise ValidationError('This response submission has already been decided.')
    approval.status, approval.decided_at = 'withdrawn', timezone.now()
    approval.save(update_fields=['status', 'decided_at'])
    item.status, item.acted_by, item.acted_at = 'cancelled', actor, approval.decided_at
    item.metadata = {**item.metadata, 'workflow_history': [*item.metadata.get('workflow_history', []),
        {'action': 'withdrawn', 'actor': actor.username, 'actor_id': actor.pk, 'comment': note,
            'at': approval.decided_at.isoformat()}]}
    item.save(update_fields=['status', 'acted_by', 'acted_at', 'metadata', 'updated_at'])
    record_note(locked_plan, actor, 'workflow_withdrawn', note)


def subject(item):
    from .presentation import source_label
    approval = ResponseApproval.objects.get(pk=item.entity_id, inbox_item=item, plan__tenant_id=item.tenant_id)
    snapshot = approval.snapshot
    return {'reference': item.reference, 'fields': {'Response plan': snapshot['title'], 'Source': source_label(snapshot['source']),
        'Submission status': approval.status, 'Template version': snapshot['template_version'],
        'Incident': snapshot['incident_id'], 'Snapshot SHA-256': approval.snapshot_sha256,
        **{f'Step {step["position"]}': f'{step["title"]} | Owner: {step["owner_name"]} | Due: {step["due_date"]}\n{step["guidance"]}'
            for step in snapshot['steps']}}, 'attachments': []}
