from io import StringIO

from celery import shared_task
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError


@shared_task
def check_product_updates():
    if settings.SL_PRODUCT_AUTHORITY_ENABLED or not settings.SL_PRODUCT_UPDATE_CHECKS or not settings.SL_PRODUCT_LICENSE_REQUIRED:
        return "not_configured"
    if not settings.SL_LICENSE_AUTHORITY_URL or not settings.SL_LICENSE_KEY or not settings.SL_LICENSE_PUBLIC_KEY:
        return "not_configured"
    from .product_updates import check_updates
    state = check_updates()
    return "unavailable" if state.error else "update_available" if state.available else "current"


@shared_task
def refresh_product_license():
    """The supplied beat/worker stack refreshes online leases every hour."""
    if not settings.SL_PRODUCT_LICENSE_REQUIRED or not settings.SL_LICENSE_AUTO_REFRESH or not settings.SL_LICENSE_AUTHORITY_URL or not settings.SL_LICENSE_KEY:
        return "not_configured"
    from .product_licensing import installed_certificate
    try:
        if installed_certificate().get("validation_mode") == "offline":
            return "offline_manual"
    except ValidationError:
        pass  # Expired or missing online certificates can still be refreshed.
    try:
        call_command("refresh_product_license", stdout=StringIO())
    except CommandError:
        # Task result gives a clear operator signal without storing keys/bodies.
        raise RuntimeError("Product licence refresh failed; inspect authority connectivity and licence status.") from None
    return "refreshed"
