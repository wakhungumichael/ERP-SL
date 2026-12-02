from django.contrib import admin
from .models import Document, DocumentEvent, DocumentVersion
from .access import visible_documents


class RepositoryAuditAdmin(admin.ModelAdmin):
    """Repository mutations go through lifecycle APIs, including for administrators."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        visible = visible_documents(request.user).values("pk")
        return qs.filter(pk__in=visible) if self.model is Document else qs.filter(document_id__in=visible)


@admin.register(Document)
class DocumentAdmin(RepositoryAuditAdmin):
    list_display = ["reference", "title", "tenant", "record_status", "current_version"]
    search_fields = ["reference", "title"]


@admin.register(DocumentVersion)
class VersionAdmin(RepositoryAuditAdmin):
    list_display = ["document", "number", "original_name", "uploaded_at", "sha256"]
    exclude = ["file", "extracted_text"]


admin.site.register(DocumentEvent, RepositoryAuditAdmin)
