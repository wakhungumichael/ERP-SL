"""Serve uploaded business files through authentication and object access checks.

Only branding images are public. Never fall back to serving an arbitrary file
from MEDIA_ROOT, even in development or for a signed-in administrator.
"""
import mimetypes
from pathlib import PurePosixPath
from django.conf import settings
from django.http import FileResponse, Http404
from django.db.models import Q
from django.views.static import serve
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.views import APIView
from Platform_API.modules.mixins import apply_tenant_filter, has_active_permission, tenant_or_403

PUBLIC_IMAGE_DIRECTORIES = {'tenant_logos', 'platform_logos', 'logos'}
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.svg'}


def public_image(path):
    parts = PurePosixPath(path).parts
    return bool(parts and parts[0] in PUBLIC_IMAGE_DIRECTORIES and PurePosixPath(path).suffix.lower() in IMAGE_SUFFIXES)


def scoped_file(request, path):
    user = request.user
    from SL_ERP.product import includes_app
    if path.startswith('projects/'):
        if not includes_app('SL_Projects'):
            raise Http404
        from SL_Projects.models import ProjectDocument, TaskAttachment
        from Platform_API.modules.projects.views import _tenant_and_activation, _require_project_read, _project_scope, _task_scope
        _tenant_and_activation(request)
        _require_project_read(user)
        for model, scope in ((ProjectDocument, {'project__in': _project_scope(user)}), (TaskAttachment, {'task__in': _task_scope(user)})):
            # Repository-managed documents must use the EDRMS download API.
            record = model.objects.filter(file=path, repository_document__isnull=True, **scope).first()
            if record:
                return record.file
        raise Http404

    if not includes_app('SL_Weighbridge'):
        raise Http404
    from SL_Weighbridge.models import Transaction, VehiclePresence, OverweightEvent, ConfigurationFile, Report
    tenant = tenant_or_403(user)
    from Platform_Core.platform import get_active_tenant_module_slugs
    if not user.is_superuser and 'weighbridge' not in get_active_tenant_module_slugs(tenant):
        raise Http404
    if has_active_permission(user, 'SL_Weighbridge.view_transaction'):
        from Platform_API.modules.weighbridge.views import TransactionDetailView
        view = TransactionDetailView(); view.request = request
        record = view.get_queryset().filter(Q(image=path) | Q(manual_receipt=path)).first()
        if record:
            return record.image if record.image.name == path else record.manual_receipt
    # Surveillance and transaction records may reference a shared camera file.
    # Authorize through the owning record rather than its storage directory.
    for model, field, permission in (
        (VehiclePresence, 'image', 'view_vehiclepresence'),
        (OverweightEvent, 'camera_image', 'view_overweightevent'),
    ):
        if has_active_permission(user, f'SL_Weighbridge.{permission}'):
            record = apply_tenant_filter(model.objects.all(), user).filter(**{field: path}).first()
            if record:
                return getattr(record, field)
    # These legacy global models have no tenant binding. They cannot be safely
    # made accessible to organization members through a guessed storage path.
    if user.is_superuser:
        for prefix, model in (('config_files/', ConfigurationFile), ('generated_reports/', Report)):
            if path.startswith(prefix):
                record = model.objects.filter(file=path).first()
                if record:
                    return record.file
    raise Http404


class UploadedMediaAPIView(APIView):
    def get_permissions(self):
        return [AllowAny()] if public_image(self.kwargs.get('path', '')) else [IsAuthenticated()]

    def get(self, request, path):
        parsed = PurePosixPath(path)
        if not path or '\\' in path or path.startswith('/') or '..' in parsed.parts:
            raise Http404
        if public_image(path):
            response = serve(request, path, document_root=settings.MEDIA_ROOT)
        else:
            file = scoped_file(request, path)
            try:
                stream = file.open('rb')
            except (OSError, ValueError):
                raise Http404
            content_type = mimetypes.guess_type(path)[0] or 'application/octet-stream'
            inline = parsed.suffix.lower() in IMAGE_SUFFIXES - {'.svg'}
            response = FileResponse(stream, as_attachment=not inline, filename=parsed.name, content_type=content_type)
        response['Cache-Control'] = 'private, no-store'
        response['Vary'] = 'Authorization, Cookie'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Content-Security-Policy'] = "sandbox; default-src 'none'"
        return response
