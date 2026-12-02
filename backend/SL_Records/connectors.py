"""Small scoped credentials and common checks for outbound scanner stations."""
import hashlib
import secrets

from Platform_API.modules.mixins import tenant_or_403
from Platform_Core.models import OrganizationMembership
from Platform_Core.platform import get_active_tenant_module_slugs
from rest_framework.exceptions import PermissionDenied, ValidationError
from .access import require


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def issue_secret():
    value = secrets.token_urlsafe(40)
    return value, digest(value)


def connector_event(actor, tenant, action, item):
    from Platform_Core.audit import log_business_event
    log_business_event(event_group="security", event_type="records_"+action, actor=actor, tenant=tenant,
        obj=item, metadata={"connector_id": item.pk})


def active_actor(user, tenant):
    if not user.is_active or tenant_or_403(user) != tenant:
        raise PermissionDenied("The integration user must be active in this organization.")
    if not OrganizationMembership.objects.filter(user=user, tenant=tenant, is_active=True).exists():
        raise PermissionDenied("Active organization membership is required.")
    if not user.is_superuser and "records" not in get_active_tenant_module_slugs(tenant):
        raise PermissionDenied("EDRMS is not enabled for this organization.")
    require(user, "view_document")


def current_role(user, tenant):
    return OrganizationMembership.objects.get(user=user, tenant=tenant, is_active=True).active_role_group_name


def bounded_integer(value, name, low, high):
    if isinstance(value, bool) or not str(value).isdigit() or not low <= int(value) <= high:
        raise ValidationError({name: f"Choose a whole number between {low} and {high}."})
    return int(value)
