import zipfile
from xml.etree.ElementTree import ParseError
from defusedxml.common import DefusedXmlException
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from .views import RecordsAPIView
from SL_Records.access import require
from SL_Records.preview import preview_bytes


class VersionPreviewAPIView(RecordsAPIView):
    def get(self, request, pk, number):
        require(request.user, 'view_document')
        document = self.document(pk)
        version = get_object_or_404(document.versions, number=number)
        try:
            body, mime, kind, note = preview_bytes(version)
        except (KeyError, ValueError, OSError, zipfile.BadZipFile, ParseError, DefusedXmlException) as exc:
            raise ValidationError('This file cannot be previewed. Download the original or contact the records administrator.') from exc
        response = HttpResponse(body, content_type=mime)
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        response['X-Records-Preview-Kind'] = kind
        response['X-Records-Preview-Note'] = note
        return response
