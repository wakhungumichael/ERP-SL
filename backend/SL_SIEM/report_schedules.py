"""Local report scheduling; no Wazuh requests or outbound messages."""
from datetime import datetime, timedelta, timezone as utc_timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import uuid

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from Platform_Core.platform import get_active_tenant_module_slugs
from .models import SecurityReportSchedule, SecurityReportRun
from .report_engine import TEMPLATES, ReportError, finish_run


def next_due(*, cadence, timezone_name, hour, weekday=0, monthday=1, after=None):
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ReportError('Choose a valid IANA timezone, such as Africa/Nairobi.') from None
    if cadence not in ('daily', 'weekly', 'monthly') or not 0 <= hour <= 23 or not 0 <= weekday <= 6 or not 1 <= monthday <= 28:
        raise ReportError('Choose a daily, weekly or monthly schedule with valid local time settings.')
    after = (after or timezone.now()).astimezone(zone)
    candidate = after.replace(hour=hour, minute=0, second=0, microsecond=0, fold=0)
    if cadence == 'daily':
        if candidate <= after:
            candidate += timedelta(days=1)
    elif cadence == 'weekly':
        candidate += timedelta(days=(weekday-after.weekday()) % 7)
        if candidate <= after:
            candidate += timedelta(days=7)
    else:
        candidate = candidate.replace(day=monthday)
        if candidate <= after:
            year, month = candidate.year, candidate.month+1
            if month == 13:
                year, month = year+1, 1
            candidate = candidate.replace(year=year, month=month)
    return candidate.astimezone(utc_timezone.utc)


def membership_permits(membership, codename, *, app_label='SL_SIEM'):
    """Use the saved organization membership, independent of browser selection."""
    if (not membership or not membership.is_active or not membership.user.is_active
            or not membership.tenant.is_active or membership.tenant.status != 'active'):
        return False
    activation = membership.tenant.module_activations.filter(module__slug='siem', module__is_active=True,
        status__in=['enabled', 'trial']).first()
    if not activation or activation.expires_at and activation.expires_at <= timezone.now():
        return False
    if membership.user.is_superuser or membership.is_org_admin:
        return True
    prefix = f'tenant:{membership.tenant_id}:'
    groups = membership.user.groups.filter(Q(name__startswith=prefix) | ~Q(name__startswith='tenant:')).exclude(
        name__in=['Tenant Admin', 'Platform Admin', 'Superadmin', 'Super Admin'])
    role = membership.effective_role_group_name()
    if role:
        return groups.filter(name=role, permissions__content_type__app_label=app_label, permissions__codename=codename).exists()
    return (groups.filter(permissions__content_type__app_label=app_label, permissions__codename=codename).exists()
        or membership.user.user_permissions.filter(content_type__app_label=app_label, codename=codename).exists())


def report_worker_tick():
    now, token = timezone.now(), uuid.uuid4()
    schedule = SecurityReportSchedule.objects.filter(enabled=True, next_run_at__lte=now).filter(
        Q(lease_until__isnull=True) | Q(lease_until__lte=now)).order_by('next_run_at', 'id').first()
    if not schedule:
        return 0
    claimed = SecurityReportSchedule.objects.filter(pk=schedule.pk, enabled=True, next_run_at=schedule.next_run_at).filter(
        Q(lease_until__isnull=True) | Q(lease_until__lte=now)).update(run_token=token,
            lease_until=now+timedelta(minutes=10), status='running', message='Compiling a local report snapshot.')
    if not claimed:
        return 0
    try:
        schedule = SecurityReportSchedule.objects.select_related('report__tenant', 'membership__tenant', 'membership__user').get(pk=schedule.pk)
        report, member = schedule.report, schedule.membership
        required = ['view_securityreport', 'add_securityreportrun', *TEMPLATES.get(report.template, {}).get('permissions', [])]
        if report.shared:
            required.append('share_securityreport')
        if (not member or member.tenant_id != schedule.tenant_id or report.tenant_id != schedule.tenant_id
                or report.template not in TEMPLATES or report.created_by_id != member.user_id
                or report.is_synthetic != schedule.is_synthetic
                or not all(membership_permits(member, permission) for permission in required)):
            SecurityReportSchedule.objects.filter(pk=schedule.pk, run_token=token).update(enabled=False, status='paused',
                message='Schedule paused: its owner no longer has the required organization or report access.')
            return 1
        with transaction.atomic():
            run, _ = SecurityReportRun.objects.get_or_create(schedule=schedule, scheduled_for=schedule.next_run_at, defaults={
                'tenant': schedule.tenant, 'report': report, 'created_by': member.user, 'template': report.template,
                'title': report.name, 'shared': report.shared, 'is_synthetic': report.is_synthetic})
        if run.status != 'ready':
            run = finish_run(run, report, member.user)
        # Coalesce missed slots rather than generating a burst after an outage.
        following = next_due(cadence=schedule.cadence, timezone_name=schedule.timezone_name,
            hour=schedule.hour, weekday=schedule.weekday, monthday=schedule.monthday)
        SecurityReportSchedule.objects.filter(pk=schedule.pk, run_token=token).update(last_run_at=timezone.now(),
            next_run_at=following, status='ready', message='Scheduled report is available in report history.')
    except Exception:
        # Keep database/provider exception text out of user-visible schedule status.
        SecurityReportSchedule.objects.filter(pk=schedule.pk, run_token=token).update(status='failed',
            next_run_at=timezone.now()+timedelta(hours=1), message='Report generation failed; retry is scheduled in one hour.')
    finally:
        SecurityReportSchedule.objects.filter(pk=schedule.pk, run_token=token).update(run_token=None, lease_until=None)
    return 1
