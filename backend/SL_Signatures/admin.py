from django.contrib import admin
from .models import Provider, ProviderCapability, Package


class PlatformOnlyAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission
    has_delete_permission = has_view_permission


@admin.register(Provider)
class ProviderAdmin(PlatformOnlyAdmin):
    list_display = ["name", "accreditation", "verified_on", "active"]
    list_filter = ["active", "accreditation", "category"]


@admin.register(Package)
class PackageAdmin(PlatformOnlyAdmin):
    list_display = ["name", "monthly_fee", "included_transactions", "active"]


admin.site.register(ProviderCapability, PlatformOnlyAdmin)
