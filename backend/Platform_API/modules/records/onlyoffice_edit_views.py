"""Authenticated ONLYOFFICE sessions and signed server callbacks.

Disabled unless explicitly enabled by the operator after acceptance testing.
"""
import http.client
import ssl
from pathlib import Path
import jwt
from django.conf import settings
from django.db import transaction
from django.core import signing
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from SL_Records.access import require, require_edit, visible_documents
from SL_Records.collaborative_sessions import join_office_session, commit_office_session
from SL_Records.models import CollaborativeOfficeSession, Document
from SL_Records.onlyoffice_security import document_server_parts, verified_callback, trusted_download_path
from SL_Records.preview import verified_bytes
from SL_Records.office_policy import onlyoffice_review
from SL_Records.office_formats import EDIT_FORMATS, VIEW_FORMATS
from SL_Records.services import ensure_mutable, event
from .onlyoffice_views import editing_enabled
from .views import RecordsAPIView


def enabled():
    return editing_enabled()


def source_url(session):
    return f'{settings.RECORDS_ONLYOFFICE_ERP_ORIGIN}/api/records/onlyoffice-sessions/{session.key}/source/'


VIEW_SALT = 'records-onlyoffice-view'


def view_source_url(ticket):
    return f'{settings.RECORDS_ONLYOFFICE_ERP_ORIGIN}/api/records/onlyoffice-views/{ticket}/source/'


def require_server_download(request, expected_url):
    header = request.headers.get('Authorization', '')
    try:
        if not header.startswith('Bearer ') or len(header) > 16391:
            raise ValueError()
        claims = jwt.decode(header[7:], settings.RECORDS_ONLYOFFICE_JWT_SECRET, algorithms=['HS256'])
        if claims.get('operation', 'download') != 'download' or claims.get('payload', {}).get('url') != expected_url:
            raise ValueError()
    except (ValueError, AttributeError, jwt.PyJWTError):
        raise ValidationError('Invalid document-server request.')


class OnlyOfficeViewConfigAPIView(RecordsAPIView):
    """Read-only, version-specific viewing. Allocates no checkout or edit session."""
    def get(self, request, pk, number):
        if not enabled():
            raise ValidationError('Self-hosted Office viewing is not enabled.')
        require(request.user, 'view_document')
        document = self.document(pk)
        version = get_object_or_404(document.versions, number=number)
        suffix = Path(version.original_name).suffix.lower()[1:]
        if suffix not in VIEW_FORMATS:
            raise ValidationError('This format uses the built-in document viewer.')
        verified_bytes(version)
        ticket = signing.dumps({'user': request.user.pk, 'document': document.pk,
            'version': version.number, 'sha256': version.sha256}, salt=VIEW_SALT, compress=True)
        config = {
            'documentType': VIEW_FORMATS[suffix],
            'document': {'fileType': suffix, 'key': f'view-{document.pk}-{version.number}-{version.sha256[:32]}',
                'title': version.original_name, 'url': view_source_url(ticket),
                'permissions': {'edit': False, 'download': False, 'comment': False,
                    'review': False, 'fillForms': False}},
            'editorConfig': {'mode': 'view',
                'user': {'id': str(request.user.pk), 'name': request.user.get_full_name() or request.user.username},
                'customization': {'macros': False, 'zoom': 100 if VIEW_FORMATS[suffix] == 'cell' else -2}},
        }
        config['token'] = jwt.encode(config, settings.RECORDS_ONLYOFFICE_JWT_SECRET, algorithm='HS256')
        response = Response({'server_url': settings.RECORDS_ONLYOFFICE_URL, 'config': config})
        response['Cache-Control'] = 'private, no-store'
        return response


class OnlyOfficeViewSourceAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, ticket):
        if not enabled():
            raise ValidationError('Self-hosted Office viewing is disabled.')
        require_server_download(request, view_source_url(ticket))
        try:
            data = signing.loads(ticket, salt=VIEW_SALT, max_age=1800)
        except signing.BadSignature:
            raise ValidationError('The Office preview has expired or is invalid. Reload the preview.')
        actor = get_object_or_404(get_user_model(), pk=data['user'], is_active=True)
        require(actor, 'view_document')
        document = get_object_or_404(visible_documents(actor), pk=data['document'])
        from Platform_Core.platform import get_active_tenant_module_slugs
        if not actor.is_superuser and 'records' not in get_active_tenant_module_slugs(document.tenant):
            raise ValidationError('EDRMS is not enabled for this organization.')
        version = get_object_or_404(document.versions, number=data['version'], sha256=data['sha256'])
        response = HttpResponse(verified_bytes(version), content_type='application/octet-stream')
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response


class OnlyOfficeAvailabilityAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, 'view_document')
        response = Response({'editing_available': enabled(), 'viewing_available': enabled(), 'server_url': settings.RECORDS_ONLYOFFICE_URL if enabled() else None})
        response['Cache-Control'] = 'private, no-store'
        return response


class OnlyOfficeSessionAPIView(RecordsAPIView):
    def post(self, request, pk):
        if not enabled():
            raise ValidationError('Self-hosted Office editing is not enabled.')
        document = self.document(pk)
        require_edit(request.user, document)
        session, _ = join_office_session(document.pk, request.user)
        version = document.versions.get(number=session.version)
        suffix = Path(version.original_name).suffix.lower()[1:]
        config = {
            'type': 'desktop',
            'documentType': EDIT_FORMATS[suffix],
            'document': {'fileType': suffix, 'key': str(session.key), 'title': version.original_name,
                         'url': source_url(session), 'permissions': {'edit': True, 'download': False}},
            'editorConfig': {'mode': 'edit', 'user': {'id': str(request.user.pk), 'name': request.user.get_full_name() or request.user.username},
                             'callbackUrl': f'{settings.RECORDS_ONLYOFFICE_ERP_ORIGIN}/api/records/onlyoffice-sessions/{session.key}/callback/',
                             'coEditing': {'mode': 'fast', 'change': True},
                             'customization': {'forcesave': False, 'compactToolbar': False,
                                 **onlyoffice_review(self.tenant, suffix)}},
        }
        config['token'] = jwt.encode(config, settings.RECORDS_ONLYOFFICE_JWT_SECRET, algorithm='HS256')
        result = Response({'server_url': settings.RECORDS_ONLYOFFICE_URL, 'config': config})
        result['Cache-Control'] = 'private, no-store'
        return result


class OnlyOfficeSourceAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, key):
        if not enabled():
            raise ValidationError('Editing is disabled.')
        session = get_object_or_404(CollaborativeOfficeSession.objects.select_related('document', 'owner'), key=key, status='active')
        require_server_download(request, source_url(session))
        document = session.document
        require(session.owner, 'change_document')
        if not visible_documents(session.owner).filter(pk=document.pk).exists():
            raise ValidationError('Document is unavailable.')
        require_edit(session.owner, document)
        ensure_mutable(document)
        if (document.legal_holds.filter(released_at__isnull=True).exists() or document.current_version != session.version
                or document.revision != session.revision or document.checked_out_by_id != session.owner_id
                or document.checked_out_at != session.checkout_at):
            raise ValidationError('The document cannot be opened for editing.')
        version = get_object_or_404(document.versions, number=session.version)
        result = HttpResponse(verified_bytes(version), content_type='application/octet-stream')
        result['Cache-Control'] = 'private, no-store'
        result['X-Content-Type-Options'] = 'nosniff'
        return result


def fetch_saved_file(url):
    path = trusted_download_path(url, settings.RECORDS_ONLYOFFICE_URL)
    host, port, _ = document_server_parts(settings.RECORDS_ONLYOFFICE_URL)
    ca = getattr(settings, 'RECORDS_ONLYOFFICE_CA_CERT', '')
    context = ssl.create_default_context(cafile=ca) if ca else ssl.create_default_context()
    connection = http.client.HTTPSConnection(host, port=port, timeout=15, context=context)
    try:
        connection.request('GET', path)
        response = connection.getresponse()
        if response.status != 200:
            raise ValidationError('The document server could not provide the saved file.')
        body = response.read(20 * 1024 * 1024 + 1)
        if not body or len(body) > 20 * 1024 * 1024:
            raise ValidationError('The edited file is empty or too large.')
        return body
    except (OSError, http.client.HTTPException):
        raise ValidationError('The document server could not be reached.')
    finally:
        connection.close()


class OnlyOfficeCallbackAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request, key):
        if not enabled():
            return Response({'error': 1}, status=503)
        try:
            session = CollaborativeOfficeSession.objects.get(key=key)
            payload = verified_callback(request.headers.get('Authorization', ''), settings.RECORDS_ONLYOFFICE_JWT_SECRET, str(session.key))
            status = payload['status']
            if status == 2:
                users = payload.get('users')
                if not isinstance(users, list) or not users or not str(users[-1]).isdigit():
                    raise ValidationError('The editing participant is missing.')
                actor = session.participants.filter(pk=int(users[-1]), is_active=True).first()
                if not actor:
                    raise ValidationError('The editing participant is not authorized.')
                body = fetch_saved_file(payload.get('url'))
                commit_office_session(session.pk, actor, body, 'Collaborative Office edit', filetype=payload.get('filetype'))
            elif status == 4:
                with transaction.atomic():
                    document = Document.objects.select_for_update().get(pk=session.document_id)
                    session = CollaborativeOfficeSession.objects.select_for_update().get(pk=session.pk)
                    if session.status == 'active':
                        if (document.checked_out_by_id != session.owner_id or document.checked_out_at != session.checkout_at
                                or document.current_version != session.version or document.revision != session.revision):
                            raise ValidationError('The editing session has changed.')
                        document.checked_out_by = document.checked_out_at = None
                        document.save(update_fields=['checked_out_by', 'checked_out_at'])
                        event(document, session.owner, 'checkin', 'Office session closed without changes.')
                        session.status = 'closed'
                        session.save(update_fields=['status', 'updated_at'])
            elif status != 1:
                raise ValidationError('The document server has not completed saving.')
        except (CollaborativeOfficeSession.DoesNotExist, ValidationError, ValueError, TypeError):
            return Response({'error': 1})
        return Response({'error': 0})
