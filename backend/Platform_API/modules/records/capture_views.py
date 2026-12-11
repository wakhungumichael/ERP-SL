from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.core import signing
from SL_Records.access import require, visible_documents
from SL_Records.capture import capture_health
from SL_Records.models import DocumentVersion
from .views import RecordsAPIView


class CaptureHealthAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "manage_record_configuration")
        return Response(capture_health(self.tenant))


class CaptureQueueHealthAPIView(RecordsAPIView):
    """Bounded, tenant-scoped indicators; no file names or exact queue counts."""
    def get(self, request):
        require(request.user, "manage_record_configuration")
        versions = DocumentVersion.objects.filter(document__tenant=self.tenant).exclude(document__record_status="disposed")
        response = Response({
            "waiting": versions.filter(extraction_status="pending").exists(),
            "needs_attention": versions.filter(extraction_status="failed").exists(),
            "partially_searchable": versions.filter(extraction_status="partial").exists(),
        })
        response["Cache-Control"] = "private, no-store"
        return response


class CaptureQueueAPIView(RecordsAPIView):
    """List visible files in a bounded status queue without a total count."""
    def get(self, request):
        require(request.user, "manage_record_configuration")
        require(request.user, "view_document")
        params = request.query_params
        if any(key not in {"status", "cursor"} or len(params.getlist(key)) != 1 for key in params):
            raise ValidationError("Invalid queue parameters.")
        status = params.get("status", "failed")
        if status not in {"failed", "pending", "partial"}:
            raise ValidationError({"status": "Choose a valid preparation status."})
        qs = DocumentVersion.objects.filter(
            document_id__in=visible_documents(request.user).values("pk"),
            document__tenant=self.tenant, extraction_status=status,
        ).exclude(document__record_status="disposed")
        if token := params.get("cursor"):
            try:
                payload = signing.loads(token, salt="records-capture-queue-v1", max_age=24 * 60 * 60)
                position = int(payload["id"])
                if payload["tenant"] != self.tenant.pk or payload["user"] != request.user.pk or payload["status"] != status or position < 1:
                    raise ValueError("Invalid cursor")
            except (signing.BadSignature, KeyError, ValueError, TypeError, OverflowError):
                raise ValidationError({"cursor": "This queue position is invalid or expired. Start again."}) from None
            qs = qs.filter(pk__gt=position)
        rows = list(qs.order_by("pk").values("id", "number", "original_name", "uploaded_at", "document_id", "document__reference", "document__title")[:26])
        more = len(rows) > 25
        page = rows[:25]
        cursor = signing.dumps({"tenant": self.tenant.pk, "user": request.user.pk, "status": status, "id": page[-1]["id"]}, salt="records-capture-queue-v1", compress=True) if more else None
        response = Response({"results": page, "has_more": more, "next_cursor": cursor})
        response["Cache-Control"] = "private, no-store"
        return response
