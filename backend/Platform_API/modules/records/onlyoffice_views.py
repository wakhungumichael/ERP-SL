"""Read-only operator readiness and authenticated server health checks."""
import http.client
import ssl
from urllib.parse import urlsplit

from django.conf import settings
from rest_framework.response import Response

from SL_Records.access import require
from SL_Records.onlyoffice_security import document_server_parts
from .views import RecordsAPIView


def https_origin(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.path not in ('', '/')
                or any(character.isspace() or character == '\\' for character in parsed.netloc)):
            return None
        return parsed.hostname, parsed.port or 443
    except (ValueError, TypeError):
        return None


def prerequisites():
    return {
        'document_server': bool(document_server_parts(getattr(settings, 'RECORDS_ONLYOFFICE_URL', ''))),
        'jwt_secret': len(getattr(settings, 'RECORDS_ONLYOFFICE_JWT_SECRET', '')) >= 32,
        'erp_https': bool(https_origin(getattr(settings, 'RECORDS_PUBLIC_URL', ''))),
        'callback_https': bool(https_origin(getattr(settings, 'RECORDS_ONLYOFFICE_ERP_ORIGIN', ''))),
    }


def editing_enabled():
    return bool(getattr(settings, 'RECORDS_ONLYOFFICE_EDITING_ENABLED', False) and all(prerequisites().values()))


class OnlyOfficeReadinessAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, 'manage_record_configuration')
        response = Response({'prerequisites': prerequisites(),
            'editing_enabled': bool(getattr(settings, 'RECORDS_ONLYOFFICE_EDITING_ENABLED', False)),
            'editing_available': editing_enabled()})
        response['Cache-Control'] = 'private, no-store'
        return response


class OnlyOfficeHealthAPIView(RecordsAPIView):
    def post(self, request):
        require(request.user, 'manage_record_configuration')
        origin = document_server_parts(getattr(settings, 'RECORDS_ONLYOFFICE_URL', ''))
        if not origin:
            return Response({'reachable': False, 'detail': 'Configure a valid HTTPS document server origin.'}, status=400)
        connection = None
        try:
            ca_cert = getattr(settings, 'RECORDS_ONLYOFFICE_CA_CERT', '')
            options = {'context': ssl.create_default_context(cafile=ca_cert)} if ca_cert else {}
            connection = http.client.HTTPSConnection(origin[0], port=origin[1], timeout=5, **options)
            connection.request('GET', origin[2] + '/healthcheck', headers={'Accept': 'text/plain'})
            result = connection.getresponse()
            body = result.read(65)
            healthy = result.status == 200 and body.strip().lower() == b'true'
        except (OSError, http.client.HTTPException):
            healthy = False
        finally:
            if connection:
                connection.close()
        response = Response({'reachable': healthy, 'editing_available': editing_enabled(),
            'detail': 'Server health endpoint responded.' if healthy else 'Document server health check failed.'})
        response['Cache-Control'] = 'private, no-store'
        return response
