"""Versioned cross-product contract. Foreign references never grant access."""
import uuid

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from SL_Records import models as m
from SL_Records.access import require_edit, visible_documents
from SL_Records.services import ensure_mutable, event
from .connector_views import (ExchangeAuthentication, ExchangeDocumentsAPIView,
    ExchangeDocumentAPIView, ExchangeDownloadAPIView, ExchangeArchiveAPIView)
from .views import RecordsAPIView


class ExchangeUnavailable(APIException):
    status_code = 503
    default_detail = "The operator must set a persistent SL_DEPLOYMENT_ID UUID before connecting products."


class ContractMixin:
    authentication_classes = [ExchangeAuthentication]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        try:
            self.instance_id = str(uuid.UUID(settings.SL_DEPLOYMENT_ID))
        except (ValueError, TypeError, AttributeError):
            raise ExchangeUnavailable() from None

    def local_id(self, uid):
        return get_object_or_404(m.DocumentIdentity.objects.filter(document__in=visible_documents(self.request.user)), uid=uid).document_id

    def identity(self, pk):
        identity, _ = m.DocumentIdentity.objects.get_or_create(document_id=pk)
        return {"instance_id": self.instance_id, "document_uid": str(identity.uid), "api_version": "1"}


class CapabilitiesAPIView(ContractMixin, RecordsAPIView):
    def get(self, request):
        return Response({"contract": "sl.records.exchange", "api_version": "1", "instance_id": self.instance_id,
            "product": settings.SL_PRODUCT_PROFILE, "modules": list(settings.SL_PRODUCT_MODULES),
            "scopes": request.auth.scopes, "features": ["capture", "read", "download", "archive", "external_references"],
            "capture_idempotency": "Idempotency-Key", "max_upload_bytes": 20 * 1024 * 1024,
            "foreign_references_grant_access": False})


class DocumentsAPIView(ContractMixin, ExchangeDocumentsAPIView):
    def get(self, request):
        response = super().get(request)
        for item in response.data.get("results", []):
            item.update(self.identity(item["id"]))
        response["Cache-Control"] = "private, no-store"
        return response

    def post(self, request):
        response = super().post(request)
        if 200 <= response.status_code < 300:
            response.data.update(self.identity(response.data["id"]))
        response["Cache-Control"] = "private, no-store"
        return response


class DocumentAPIView(ContractMixin, ExchangeDocumentAPIView):
    def get(self, request, uid):
        pk = self.local_id(uid)
        response = super().get(request, pk)
        response.data.update(self.identity(pk))
        response["Cache-Control"] = "private, no-store"
        return response


class DownloadAPIView(ContractMixin, ExchangeDownloadAPIView):
    def get(self, request, uid, number):
        return super().get(request, self.local_id(uid), number)


class ArchiveAPIView(ContractMixin, ExchangeArchiveAPIView):
    def post(self, request, uid):
        return super().post(request, self.local_id(uid))


class ReferenceInput(serializers.Serializer):
    source_instance = serializers.UUIDField()
    source_module = serializers.SlugField(max_length=80)
    entity_type = serializers.SlugField(max_length=80)
    entity_id = serializers.CharField(max_length=180, trim_whitespace=True)


class ReferencesAPIView(ContractMixin, RecordsAPIView):
    def get(self, request, uid):
        pk = self.local_id(uid)
        from rest_framework.pagination import PageNumberPagination
        paginator = PageNumberPagination()
        paginator.page_size = 100
        rows = m.ExternalDocumentReference.objects.filter(document_id=pk).order_by("pk").values(
            "uid", "source_instance", "source_module", "entity_type", "entity_id")
        response = paginator.get_paginated_response(list(paginator.paginate_queryset(rows, request)))
        response.data.update(self.identity(pk))
        return response

    @transaction.atomic
    def post(self, request, uid):
        document = self.document(self.local_id(uid), lock=True)
        require_edit(request.user, document)
        ensure_mutable(document)
        if document.legal_holds.filter(released_at__isnull=True).exists():
            from rest_framework.exceptions import ValidationError
            raise ValidationError("A legal hold blocks changes to external references.")
        serializer = ReferenceInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        reference, created = m.ExternalDocumentReference.objects.get_or_create(document=document,
            **serializer.validated_data, defaults={"created_by": request.user})
        if created:
            event(document, request.user, "external_reference_added", "External product reference recorded.",
                  details={"reference_uid": str(reference.uid), "source_instance": str(reference.source_instance), "source_module": reference.source_module})
        return Response({**self.identity(document.pk), "reference_uid": str(reference.uid), "replayed": not created}, status=201 if created else 200)
