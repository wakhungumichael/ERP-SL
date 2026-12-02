# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse, HttpResponseNotFound
from django.shortcuts import redirect
from django.urls import include, path
from Platform_API.media_views import UploadedMediaAPIView


def healthz(request):
    return JsonResponse({"status": "ok"})


def frontend_login_redirect(request, tenant_code=None):
    login_path = f"/login/{tenant_code}" if tenant_code else "/login"
    frontend_url = settings.ERP_FRONTEND_URL.rstrip("/")
    if not frontend_url and request.get_host().split(":", 1)[0] in {"localhost", "127.0.0.1"}:
        frontend_url = "http://localhost:5173"
    if not frontend_url:
        return JsonResponse(
            {"error": "ERP_FRONTEND_URL must be configured for browser login links."},
            status=503,
        )
    return redirect(f"{frontend_url}{login_path}")


urlpatterns = [
    # This prefix is private even when Django serves development media.
    path("media/records_private/<path:unused>", lambda request, unused: HttpResponseNotFound()),
    path("media/<path:path>", UploadedMediaAPIView.as_view(), name="uploaded-media"),
    # Health check (proxied at /api/healthz)
    path("api/healthz", healthz, name="healthz"),
    # Platform module API
    path("api/platform/", include("Platform_API.modules.platform.urls")),
    # Commercial Weighbridge API
    # Payments API
    # Accounting API
    # Sales API (Estimates, Products & Services, Recurring Invoices)
    # Purchases API (Bills, Vendors)
    # CRM API
    # HR API
    # Procurement API
    # Budgeting API
    # Inventory API
    # Ticketing API
    # Projects and internal work management API
    # Django admin (accessible at /admin/)
    path("admin/", admin.site.urls),
]

for slug, definition in settings.SL_PRODUCT["definitions"].items():
    if slug != "platform-core":
        urlpatterns.append(path(f"api/{definition['api_prefix']}/", include(f"Platform_API.modules.{definition['api_module']}.urls")))

if settings.SL_PRODUCT_PROFILE == "erp":
    for prefix in ("payments", "accounting", "purchases"):
        urlpatterns.append(path(f"api/{prefix}/", include(f"Platform_API.modules.{prefix}.urls")))

# Makes older invitation links that pointed at the API host recoverable.
urlpatterns += [
    path("login/<slug:tenant_code>", frontend_login_redirect, name="frontend-tenant-login-redirect"),
    path("login", frontend_login_redirect, name="frontend-login-redirect"),
]

# Admin customisation
admin.site.site_header = "SL-ERP Administration"
admin.site.site_title = "SL-ERP"
admin.site.index_title = "Platform Administration"
