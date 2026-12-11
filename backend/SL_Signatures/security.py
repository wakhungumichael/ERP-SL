import hashlib
import secrets

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError

from Platform_API.modules.mixins import has_active_permission, tenant_or_403
from Platform_Core.models import OrganizationMembership
from .models import ApiClient


def digest_token(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_token():
    return secrets.token_urlsafe(32)


def uuid_value(value):
    import uuid
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Choose a valid signing record identifier.") from None


def context(user):
    tenant = tenant_or_403(user)
    if tenant is None:
        raise PermissionDenied("Select an organization before using signing services.")
    membership = OrganizationMembership.objects.filter(user=user, tenant=tenant, is_active=True).first()
    if not membership:
        raise PermissionDenied("An active organization membership is required.")
    if not tenant.is_active or tenant.status in ("suspended", "archived") or (membership.branch and not membership.branch.is_active):
        raise PermissionDenied("This organization or branch is inactive.")
    return tenant, membership.branch


def require(user, action, auth=None):
    if isinstance(auth, ApiClient) and action not in auth.scopes:
        raise PermissionDenied("This API client does not have the required scope.")
    if not has_active_permission(user, f"SL_Signatures.signature_{action}"):
        raise PermissionDenied("Your selected role cannot perform this signing action.")


def scope(qs, user, *, shared=False):
    tenant, branch = context(user)
    qs = qs.filter(tenant=tenant)
    if shared and branch:
        from django.db.models import Q
        return qs.filter(Q(branch=branch) | Q(branch__isnull=True))
    return qs.filter(branch=branch)


class SigningClientAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer slsign_"):
            return None
        client = ApiClient.objects.select_related("owner", "tenant").filter(
            key_hash=digest_token(header[7:]), active=True).first()
        if not client or not client.owner.is_active:
            raise AuthenticationFailed("Invalid signing API key.")
        tenant, branch = context(client.owner)
        if tenant.pk != client.tenant_id or getattr(branch, "pk", None) != client.branch_id:
            raise AuthenticationFailed("The API client's organization or branch is no longer active for its owner.")
        return client.owner, client

    def authenticate_header(self, request):
        return "Bearer"
