import hashlib
import json
import csv
from pathlib import Path

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.http import FileResponse, HttpResponse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from Platform_API.modules.mixins import tenant_or_403
from Platform_Core.models import OrganizationMembership, SystemNotification
from Platform_Core.audit import log_business_event
from Platform_Core.platform import get_active_tenant_module_slugs
from SL_Records.experience import readiness, requirements
from SL_Records.metadata import lineage
from SL_Records.classification import ClassificationGraph, classification_locations
from SL_Records import models as m
from SL_Records.access import can_edit, filter_event_document_references, filter_work_links, is_admin, require, require_edit, visible_documents
from SL_Records.metadata import effective_class, template, validate_metadata
from SL_Records.services import add_version, ensure_mutable, event, next_reference, set_retention, validate_registration
from .serializers import (ClassificationSerializer, DataClassSerializer, DescriptorSerializer, DocumentSerializer,
    MetadataFieldSerializer, RegistrySerializer, RetentionSerializer, SequenceSerializer, VersionSerializer, CaptureProfileSerializer, same_tenant)


class RecordsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.tenant = tenant_or_403(request.user)
        if self.tenant is None:
            raise ValidationError("Select an organization workspace first.")
        if not request.user.is_superuser and "records" not in get_active_tenant_module_slugs(self.tenant):
            raise PermissionDenied("EDRMS is not enabled for this organization.")

    def context(self):
        return {"tenant": self.tenant, "request": self.request}

    def document(self, pk, *, lock=False):
        qs = visible_documents(self.request.user)
        if lock:
            qs = m.Document.objects.select_for_update().filter(pk__in=qs.values("pk"))
        return get_object_or_404(qs, pk=pk)


CONFIG = {
    "data-classes": (m.DataClass, DataClassSerializer),
    "descriptors": (m.Descriptor, DescriptorSerializer),
    "fields": (m.MetadataField, MetadataFieldSerializer),
    "classifications": (m.Classification, ClassificationSerializer),
    "retention-schedules": (m.RetentionSchedule, RetentionSerializer),
    "numbering": (m.NumberingSequence, SequenceSerializer),
    "capture-profiles": (m.CaptureProfile, CaptureProfileSerializer),
}


class ConfigurationAPIView(RecordsAPIView):
    def get(self, request, kind=None, pk=None):
        require(request.user, "view_document")
        if kind is None:
            excluded = set(request.query_params.get("exclude", "").split(","))
            result = {key: serializer(model.objects.filter(tenant=self.tenant).order_by("pk"), many=True).data for key, (model, serializer) in CONFIG.items() if key not in excluded}
            if "classifications" in excluded:
                result["classifications"] = []
                if selected := request.query_params.get("classification"):
                    if not selected.isdigit():
                        raise ValidationError({"classification": "Choose a valid location."})
                    node = m.Classification.objects.filter(tenant=self.tenant, pk=selected).first()
                    if node:
                        ancestors = ClassificationGraph(self.tenant).ancestors([node.pk])
                        result["classifications"] = ClassificationSerializer(m.Classification.objects.filter(tenant=self.tenant, pk__in=ancestors), many=True).data
            result["users"] = list(OrganizationMembership.objects.filter(tenant=self.tenant, is_active=True).values("user_id", "user__username", "user__first_name", "user__last_name").distinct())
            result["branches"] = list(self.tenant.branches.values("id", "name"))
            return Response(result)
        model, serializer = CONFIG.get(kind, (None, None))
        if model is None:
            raise ValidationError("Unknown configuration type.")
        if pk:
            return Response(serializer(get_object_or_404(model, tenant=self.tenant, pk=pk)).data)
        if "page" in request.query_params:
            qs = model.objects.filter(tenant=self.tenant)
            if query := request.query_params.get("q", "").strip():
                fields = {f.name for f in model._meta.fields}
                predicate = Q()
                for field in ("name", "code", "prefix"):
                    if field in fields:
                        predicate |= Q(**{field + "__icontains": query[:200]})
                qs = qs.filter(predicate)
            ordering = request.query_params.get("ordering", "pk")
            allowed = {f.name for f in model._meta.fields if f.name in {"name", "code", "pk", "id", "position", "retention_days", "prefix"}}
            allowed.add("pk")
            if ordering not in allowed | {f"-{field}" for field in allowed}:
                raise ValidationError({"ordering": "Choose a supported configuration sort order."})
            paginator = PageNumberPagination()
            paginator.page_size = 25
            paginator.page_size_query_param = "page_size"
            paginator.max_page_size = 100
            page = paginator.paginate_queryset(qs.order_by(ordering, "pk"), request)
            return paginator.get_paginated_response(serializer(page, many=True).data)
        return Response(serializer(model.objects.filter(tenant=self.tenant), many=True).data)

    @transaction.atomic
    def post(self, request, kind):
        require(request.user, "manage_record_configuration")
        if kind == "classifications":
            type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        model, serializer_class = CONFIG.get(kind, (None, None))
        if not model:
            raise ValidationError("Unknown configuration type.")
        serializer = serializer_class(data=request.data, context=self.context())
        serializer.is_valid(raise_exception=True)
        item = serializer.save(tenant=self.tenant)
        log_business_event(event_group="system", event_type="records_configuration_created", tenant=self.tenant, actor=request.user,
            obj=item, metadata={"kind": kind, "after": serializer_class(item).data})
        return Response(serializer_class(item).data, status=201)

    @transaction.atomic
    def patch(self, request, kind, pk):
        require(request.user, "manage_record_configuration")
        if kind == "classifications":
            type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        model, serializer_class = CONFIG.get(kind, (None, None))
        if not model:
            raise ValidationError("Unknown configuration type.")
        item = get_object_or_404(model.objects.select_for_update(), tenant=self.tenant, pk=pk)
        before = dict(serializer_class(item).data)
        serializer = serializer_class(item, data=request.data, partial=True, context=self.context())
        serializer.is_valid(raise_exception=True)
        extra = {"revision": item.revision + 1} if hasattr(item, "revision") else {}
        serializer.save(**extra)
        log_business_event(event_group="system", event_type="records_configuration_changed", tenant=self.tenant, actor=request.user,
            obj=item, metadata={"kind": kind, "before": before, "after": serializer.data})
        return Response(serializer.data)


class TemplateAPIView(RecordsAPIView):
    def get(self, request, pk):
        require(request.user, "view_document")
        return Response(template(get_object_or_404(m.DataClass, tenant=self.tenant, pk=pk)))


def filter_documents(qs, params, user=None):
    if governance := params.get("governance"):
        if governance == "holds":
            qs = qs.filter(legal_holds__released_at__isnull=True, legal_holds__isnull=False)
        elif governance == "pending":
            qs = qs.filter(record_status="disposition_pending")
        elif governance == "due":
            qs = qs.filter(record_status__in=["record", "archived"], retention_due__lte=timezone.localdate())
        else:
            raise ValidationError({"governance": "Choose holds, pending or due."})
    if user is not None:
        if params.get("mine") == "true":
            qs = qs.filter(owner=user)
        if params.get("assigned_to_me") == "true":
            qs = qs.filter(registry__assigned_to=user)
        if params.get("review_due") == "true":
            qs = qs.filter(Q(review_date__lte=timezone.localdate()) | Q(retention_due__lte=timezone.localdate())).exclude(record_status="disposed")
    if params.get("registry") == "true":
        qs = qs.filter(registry__isnull=False)
    if params.get("completed") == "true":
        qs = qs.filter(registry__completed_at__isnull=False)
    for key in ("department", "document_type", "record_status", "workflow_status", "confidentiality", "data_class", "classification"):
        if value := params.get(key):
            if key in {"data_class", "classification"} and not str(value).isdigit():
                raise ValidationError({key: "Choose a numeric ID."})
            if key == "classification" and params.get("include_descendants") == "true":
                # Tenant-only traversal; document visibility is still applied by the caller.
                selected = ClassificationGraph(tenant_or_403(user)).descendants([int(value)]) if user else {int(value)}
                qs = qs.filter(classification_id__in=selected)
            else:
                qs = qs.filter(**{key: value})
    work_filters = {key: params.get(key) for key in ("project", "task", "milestone", "issue") if params.get(key)}
    if work_filters:
        from types import SimpleNamespace
        from SL_ERP.product import includes_app
        from .experience_views import choice_queryset
        if user is None:
            raise PermissionDenied("A user context is required for work-item filters.")
        for key, value in work_filters.items():
            if not includes_app("SL_Ticketing" if key == "issue" else "SL_Projects"):
                raise ValidationError({key: "This local integration is not installed. Use external references."})
            if not str(value).isdigit():
                raise ValidationError({key: "Choose a numeric ID."})
        request = SimpleNamespace(user=user)
        tenant = tenant_or_403(user)
        scopes = {kind: choice_queryset(request, tenant, kind) for kind in ("project", "task", "milestone", "issue")
                  if includes_app("SL_Ticketing" if kind == "issue" else "SL_Projects")}
        # A missing or inaccessible selection has the same empty result. The
        # linked row must also pass all of its target scopes, as in detail.
        if any(not scopes[key].filter(pk=value).exists() for key, value in work_filters.items()):
            return qs.none()
        links = m.DocumentLink.objects.all()
        for kind in ("project", "task", "milestone", "issue"):
            field = f"{kind}_id"
            links = links.filter(Q(**{f"{field}__isnull": True}) | Q(**{f"{field}__in": scopes[kind].values("pk")})) if kind in scopes else links.filter(**{f"{field}__isnull": True})
        for key, value in work_filters.items():
            matching = links.filter(Q(project_id=value) | Q(task__project_id=value) | Q(milestone__project_id=value)) if key == "project" else links.filter(**{f"{key}_id": value})
            qs = qs.filter(pk__in=matching.values("document_id"))
    if value := params.get("q"):
        from SL_Records.search import full_text_filter
        fallback = Q(reference__icontains=value) | Q(title__icontains=value) | Q(subject__icontains=value) | Q(description__icontains=value) | Q(keywords__icontains=value) | Q(metadata__icontains=value) | Q(versions__number=models_current_version(), versions__extracted_text__icontains=value)
        qs = full_text_filter(qs, value, fallback)
    dates = {}
    for key, op in (("date_from", "gte"), ("date_to", "lte")):
        if value := params.get(key):
            try:
                parsed = parse_date(value)
            except (TypeError, ValueError):
                parsed = None
            if parsed is None:
                raise ValidationError({key: "Use a valid date: YYYY-MM-DD."})
            dates[key] = parsed
            basis = params.get("date_basis", "created_at")
            if basis not in {"created_at", "document_date", "received_date", "review_date", "retention_due", "registered_at"}:
                raise ValidationError({"date_basis": "Choose a supported date basis."})
            lookup = basis + ("__date" if basis in {"created_at", "registered_at"} else "")
            qs = qs.filter(**{f"{lookup}__{op}": parsed})
    if len(dates) == 2 and dates["date_from"] > dates["date_to"]:
        raise ValidationError({"date_to": "End date cannot precede start date."})
    if direction := params.get("direction"):
        qs = qs.filter(registry__direction=direction)
    if params.get("pending") == "true":
        qs = qs.filter(registry__isnull=False, registry__completed_at__isnull=True)
    if params.get("overdue") == "true":
        qs = qs.filter(registry__completed_at__isnull=True, registry__due_date__lt=timezone.localdate())
    for key, value in params.items():
        if key.startswith("metadata."):
            code = key.removeprefix("metadata.")
            if not code.replace("-", "").replace("_", "").isalnum() or "__" in code:
                raise ValidationError("Invalid metadata filter code.")
            from django.db.models.fields.json import KeyTextTransform
            qs = qs.annotate(records_metadata_value=KeyTextTransform(code, "metadata")).filter(records_metadata_value=value)
    return qs.distinct()


def models_current_version():
    from django.db.models import F
    return F("current_version")


class DocumentsAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        qs = filter_documents(visible_documents(request.user), request.query_params, request.user)
        ordering = request.query_params.get("ordering") or ("relevance" if request.query_params.get("q") and hasattr(qs.query, "annotations") and "records_relevance" in qs.query.annotations else "-created_at")
        if ordering not in {"-created_at", "created_at", "updated_at", "-updated_at", "reference", "-reference", "title", "-title", "review_date", "-review_date", "record_status", "-record_status", "registry__due_date", "-registry__due_date", "retention_due", "-retention_due", "relevance"}:
            raise ValidationError({"ordering": "Choose a supported document sort order."})
        if ordering == "relevance":
            ordering = "records_relevance" if "records_relevance" in qs.query.annotations else "-created_at"
        current_file = m.DocumentVersion.objects.filter(document_id=OuterRef("pk"), number=OuterRef("current_version"))
        holds = m.LegalHold.objects.filter(document_id=OuterRef("pk"), released_at__isnull=True)
        qs = qs.annotate(current_file_name=Subquery(current_file.values("original_name")[:1]), has_active_legal_hold=Exists(holds)).order_by(ordering, "pk")
        facets = {field: list(qs.order_by().values(field).annotate(count=Count("pk", distinct=True))) for field in ("department", "record_status", "confidentiality", "data_class")}
        paginator = PageNumberPagination()
        paginator.page_size = 25
        paginator.page_size_query_param = "page_size"
        paginator.max_page_size = 100
        page = paginator.paginate_queryset(qs.select_related("classification", "data_class", "owner", "registry").prefetch_related("related_documents"), request)
        response = paginator.get_paginated_response(DocumentSerializer(page, many=True, context=self.context()).data)
        if request.query_params.get("governance") == "holds":
            holds = m.LegalHold.objects.filter(document_id__in=[item.pk for item in page], released_at__isnull=True).order_by("-placed_at", "-pk")
            by_document = {}
            for hold in holds:
                entry = by_document.setdefault(hold.document_id, {"reason": hold.reason, "count": 0})
                entry["count"] += 1
            for row in response.data["results"]:
                row["active_hold_summary"] = by_document.get(row["id"])
        response.data["facets"] = facets
        response.data["summary"] = qs.aggregate(
            total=Count("pk", distinct=True),
            drafts=Count("pk", filter=Q(record_status="draft"), distinct=True),
            in_review=Count("pk", filter=Q(workflow_status="in_progress"), distinct=True),
            official=Count("pk", filter=Q(record_status__in=["record", "archived"]), distinct=True),
            on_hold=Count("pk", filter=Q(legal_holds__isnull=False, legal_holds__released_at__isnull=True), distinct=True),
            pending=Count("pk", filter=Q(registry__isnull=False, registry__completed_at__isnull=True), distinct=True),
            overdue=Count("pk", filter=Q(registry__isnull=False, registry__completed_at__isnull=True, registry__due_date__lt=timezone.localdate()), distinct=True),
            completed=Count("pk", filter=Q(registry__completed_at__isnull=False), distinct=True),
        )
        return response

    @transaction.atomic
    def post(self, request):
        require(request.user, "add_document")
        # Multipart uploads carry the metadata payload as JSON in `data`.
        try:
            data = json.loads(request.data["data"]) if "data" in request.data else request.data
        except (TypeError, ValueError):
            raise ValidationError({"data": "Provide a valid document JSON object."})
        if not isinstance(data, dict):
            raise ValidationError({"data": "Expected a document object."})
        from SL_Records.capture import get_profile, profile_defaults, profile_snapshot
        data = dict(data)
        profile = get_profile(self.tenant, data.pop("capture_profile", None))
        if profile:
            data = profile_defaults(profile, data)
        serializer = DocumentSerializer(data=data, context=self.context())
        serializer.is_valid(raise_exception=True)
        reference = next_reference(self.tenant, department=serializer.validated_data.get("department", ""), document_type=serializer.validated_data.get("document_type", ""), direction=serializer.validated_data.get("direction", ""))
        document = serializer.save(tenant=self.tenant, reference=reference, created_by=request.user, owner=serializer.validated_data.get("owner", request.user), capture_settings=profile_snapshot(profile) if profile else {})
        event(document, request.user, "captured")
        if upload := request.FILES.get("file"):
            add_version(document, upload, request.user, reason="Initial capture", capture_settings=profile_snapshot(profile) if profile else None)
            document.refresh_from_db()
        return Response(DocumentSerializer(document, context=self.context()).data, status=201)


class DocumentBrowseAPIView(RecordsAPIView):
    """Forward-only keyset browsing, avoiding full counts and deep offsets.

    Each cursor is bound to the tenant, user and exact filters. Visibility is
    re-evaluated on every request, including after a permission is revoked.
    """
    def get(self, request):
        import hashlib
        from django.core import signing
        from django.utils.dateparse import parse_datetime

        require(request.user, "view_document")
        allowed = {"q", "governance", "mine", "assigned_to_me", "review_due", "registry", "completed",
                   "department", "document_type", "record_status", "workflow_status", "confidentiality", "data_class",
                   "classification", "include_descendants", "project", "task", "milestone", "issue", "date_from",
                   "date_to", "date_basis", "direction", "pending", "overdue", "cursor", "page_size"}
        if any(key not in allowed and not key.startswith("metadata.") for key in request.query_params):
            raise ValidationError("Unsupported browse filter.")
        if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise ValidationError("Specify each browse filter only once.")
        try:
            size = int(request.query_params.get("page_size", "25"))
        except ValueError:
            raise ValidationError({"page_size": "Choose a number from 1 to 100."}) from None
        if not 1 <= size <= 100:
            raise ValidationError({"page_size": "Choose a number from 1 to 100."})
        filters = sorted((key, request.query_params[key]) for key in request.query_params if key not in {"cursor", "page_size"})
        fingerprint = hashlib.sha256(json.dumps(filters, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        qs = filter_documents(visible_documents(request.user), request.query_params, request.user)
        if token := request.query_params.get("cursor"):
            try:
                payload = signing.loads(token, salt="records-browse-v1", max_age=24 * 60 * 60)
                position = parse_datetime(payload["created_at"])
                pk = int(payload["id"])
                if payload["tenant"] != self.tenant.pk or payload["user"] != request.user.pk or payload["filters"] != fingerprint or not position or not timezone.is_aware(position) or pk < 1:
                    raise ValueError("Invalid cursor")
            except (signing.BadSignature, KeyError, ValueError, TypeError, OverflowError):
                raise ValidationError({"cursor": "This browse position is invalid or expired. Start again."}) from None
            qs = qs.filter(Q(created_at__lt=position) | Q(created_at=position, pk__lt=pk))
        current_file = m.DocumentVersion.objects.filter(document_id=OuterRef("pk"), number=OuterRef("current_version"))
        holds = m.LegalHold.objects.filter(document_id=OuterRef("pk"), released_at__isnull=True)
        qs = qs.annotate(current_file_name=Subquery(current_file.values("original_name")[:1]), has_active_legal_hold=Exists(holds))
        rows = list(qs.select_related("classification", "data_class", "owner", "registry").prefetch_related("related_documents").order_by("-created_at", "-pk")[:size + 1])
        has_more = len(rows) > size
        page = rows[:size]
        cursor = signing.dumps({"tenant": self.tenant.pk, "user": request.user.pk, "filters": fingerprint,
                                "created_at": page[-1].created_at.isoformat(), "id": page[-1].pk}, salt="records-browse-v1", compress=True) if has_more else None
        response = Response({"results": DocumentSerializer(page, many=True, context=self.context()).data,
                             "next_cursor": cursor, "has_more": has_more})
        response["Cache-Control"] = "private, no-store"
        return response


class GovernanceHistoryAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        visible = visible_documents(request.user).values("pk")
        events = m.DocumentEvent.objects.filter(document_id__in=visible, action__in=["archive", "approve-disposition"]).select_related("document").order_by("-created_at", "-pk")
        if query := request.query_params.get("q", "").strip():
            events = events.filter(Q(document__reference__icontains=query[:200]) | Q(document__title__icontains=query[:200]) | Q(snapshot__reference__icontains=query[:200]) | Q(snapshot__title__icontains=query[:200]))
        paginator = PageNumberPagination()
        paginator.page_size = 25
        paginator.page_size_query_param = "page_size"
        paginator.max_page_size = 100
        page = paginator.paginate_queryset(events, request)
        return paginator.get_paginated_response([
            {"id": item.pk, "document_id": item.document_id,
             "reference": item.snapshot.get("reference") or item.document.reference,
             "title": item.snapshot.get("title") or item.document.title,
             "action": item.action, "created_at": item.created_at}
            for item in page
        ])


class DocumentVersionMetadataAPIView(RecordsAPIView):
    def get(self, request, pk, number):
        require(request.user, "view_document")
        document = self.document(pk)
        version = get_object_or_404(document.versions.select_related("document", "uploaded_by"), number=number)
        response = Response(VersionSerializer(version, context=self.context()).data)
        response["Cache-Control"] = "private, no-store"
        return response


class DocumentHistoryBrowseAPIView(RecordsAPIView):
    """Permission-checked keyset pages for potentially long document histories."""

    def get(self, request, pk, kind):
        from django.core import signing
        from django.utils.dateparse import parse_datetime

        require(request.user, "view_document")
        document = self.document(pk)
        if kind not in {"versions", "events"}:
            raise ValidationError({"kind": "Choose versions or events."})
        if any(key not in {"cursor", "page_size"} or len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            raise ValidationError("Unsupported or repeated history parameter.")
        try:
            size = int(request.query_params.get("page_size", "25"))
        except ValueError:
            raise ValidationError({"page_size": "Choose a number from 1 to 100."}) from None
        if not 1 <= size <= 100:
            raise ValidationError({"page_size": "Choose a number from 1 to 100."})

        position = None
        if token := request.query_params.get("cursor"):
            try:
                position = signing.loads(token, salt="records-history-v1", max_age=24 * 60 * 60)
                if (position["tenant"] != self.tenant.pk or position["user"] != request.user.pk
                        or position["document"] != document.pk or position["kind"] != kind):
                    raise ValueError("Wrong cursor scope")
                number = int(position["number"])
                if number < 1:
                    raise ValueError("Invalid position")
                if kind == "events":
                    timestamp = parse_datetime(position["created_at"])
                    if not timestamp or not timezone.is_aware(timestamp):
                        raise ValueError("Invalid timestamp")
            except (signing.BadSignature, KeyError, ValueError, TypeError, OverflowError):
                raise ValidationError({"cursor": "This history position is invalid or expired. Start again."}) from None

        if kind == "versions":
            qs = document.versions.select_related("document", "uploaded_by").order_by("-number")
            if position:
                qs = qs.filter(number__lt=number)
            rows = list(qs[:size + 1])
            page = rows[:size]
            result = VersionSerializer(page, many=True, context=self.context()).data
        else:
            qs = document.events.order_by("-created_at", "-id")
            if position:
                qs = qs.filter(Q(created_at__lt=timestamp) | Q(created_at=timestamp, pk__lt=number))
            rows = list(qs.values("id", "action", "reason", "snapshot", "actor__username", "created_at")[:size + 1])
            filter_event_document_references(rows, request.user)
            page = rows[:size]
            result = page

        has_more = len(rows) > size
        next_cursor = None
        if has_more:
            last = page[-1]
            payload = {"tenant": self.tenant.pk, "user": request.user.pk, "document": document.pk, "kind": kind}
            if kind == "versions":
                payload["number"] = last.number
            else:
                payload.update(number=last["id"], created_at=last["created_at"].isoformat())
            next_cursor = signing.dumps(payload, salt="records-history-v1", compress=True)
        response_data = {"results": result, "has_more": has_more, "next_cursor": next_cursor}
        if kind == "events":
            # The first older event is needed to describe the last visible
            # event's change accurately, including at a page boundary.
            response_data["previous_snapshot"] = rows[size]["snapshot"] if has_more else None
        response = Response(response_data)
        response["Cache-Control"] = "private, no-store"
        return response


class DocumentAPIView(RecordsAPIView):
    def get(self, request, pk):
        document = self.document(pk)
        summary = request.query_params.get("summary") == "true"
        data = dict(DocumentSerializer(document, context={**self.context(), "records_summary": summary}).data)
        # Summary serialization omits the full related-document ID list; the
        # inspector uses the bounded, permission-filtered labels below.
        data["template"] = template(effective_class(document))
        if document.declared_at:
            declaration = document.events.filter(action="declare").first()
            if declaration:
                data["template"] = declaration.snapshot.get("template", data["template"])
        versions = document.versions.select_related("document", "uploaded_by")
        events = document.events
        if summary:
            # The inspector needs the current file and a short approval trail;
            # full version and activity history remain on the document page.
            versions = versions.order_by("-number")[:5]
            events = events.filter(action__startswith="workflow_")[:5]
        elif request.query_params.get("exclude_events") == "true":
            events = events.none()
        if not summary and request.query_params.get("recent_versions") == "true":
            versions = versions.order_by("-number")[:2]
        data["versions"] = VersionSerializer(versions, many=True).data
        data["events"] = filter_event_document_references(list(events.values("id", "action", "reason", "snapshot", "actor__username", "created_at")), request.user)
        holds = document.legal_holds.order_by("-placed_at", "-pk")
        data["holds"] = list((holds[:5] if summary else holds).values())
        data["links"] = [] if summary else filter_work_links(list(document.links.values()), request.user)
        from .experience_views import choice_queryset, choice_label
        from SL_ERP.product import includes_app
        data["local_integrations"] = {"projects": includes_app("SL_Projects"), "ticketing": includes_app("SL_Ticketing")}
        for kind in ("project", "task", "milestone", "issue"):
            if not includes_app("SL_Ticketing" if kind == "issue" else "SL_Projects"):
                continue
            labels = {obj.pk: choice_label(kind, obj) for obj in choice_queryset(request, self.tenant, kind).filter(pk__in=[row.get(f"{kind}_id") for row in data["links"]])}
            for row in data["links"]:
                row[f"{kind}_label"] = labels.get(row.get(f"{kind}_id"), "Unavailable work item")
        data["access"] = list(document.access_grants.values("id", "user_id", "user__username", "can_edit")) if not summary and (can_edit(request.user, document) or is_admin(request.user)) else []
        data["registry"] = RegistrySerializer(document.registry, context=self.context()).data if hasattr(document, "registry") else None
        data["can_edit"] = can_edit(request.user, document)
        data["standard_requirements"] = requirements(effective_class(document))
        data["readiness"] = readiness(document, request.user)
        data["classification_path"] = [{"id": n.pk, "name": n.name, "code": n.code} for n in lineage(document.classification)]
        data["classification_locations"] = classification_locations(self.tenant, document.classification_id) if document.classification_id else []
        data["access_summary"] = {
            "owner": document.owner.get_full_name() or document.owner.username,
            "custodian": (document.custodian.get_full_name() or document.custodian.username) if document.custodian else None,
            "sharing": "Project/task access scope" if document.project_access_only else "Internal documents are shared with permitted readers in branch scope",
            "confidentiality": document.confidentiality,
            "note": "Only selected roles with classified document permission can view this document." if document.role_restricted else "Owner, custodian, explicit grants, organization administrators and current workflow assignments can provide access. Revoking one grant does not remove other access bases.",
        }
        from Platform_Core.models import WorkflowInboxItem
        from Platform_API.modules.platform.views import _workflow_actor_can_view
        data["review_id"] = next((item.pk for item in WorkflowInboxItem.objects.filter(tenant=self.tenant, module_slug="records", entity_type="document", entity_id=document.pk, status__in=["pending", "deferred"]).order_by("-pk") if _workflow_actor_can_view(item, request.user)), None)
        related = visible_documents(request.user).filter(pk__in=document.related_documents.values("pk")).order_by("-pk").values("id", "reference", "title")
        data["related_document_labels"] = list(related[:5] if summary else related)
        data["parent_label"] = next(iter(visible_documents(request.user).filter(pk=document.parent_id).values("id", "reference", "title")), None)
        return Response(data)

    @transaction.atomic
    def patch(self, request, pk):
        document = self.document(pk, lock=True)
        require_edit(request.user, document)
        ensure_mutable(document)
        if request.data.get("revision") != document.revision:
            raise ValidationError("This document changed. Reload before saving.")
        changed_classification = any(key in request.data and str(request.data[key] or "") != str(getattr(document, f"{key}_id") or "") for key in ("data_class", "classification"))
        if changed_classification:
            require(request.user, "manage_record_configuration")
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": "Explain the metadata change or reclassification."})
        serializer = DocumentSerializer(document, data=request.data, partial=True, context=self.context())
        serializer.is_valid(raise_exception=True)
        serializer.save()
        validate_metadata(document, complete=document.record_status == "registered")
        document.workflow_status, document.workflow_stage = "draft", ""
        document.save(update_fields=["workflow_status", "workflow_stage", "updated_at"])
        event(document, request.user, "reclassified" if changed_classification else "metadata_changed", reason)
        return Response(DocumentSerializer(document, context=self.context()).data)


class VersionsAPIView(RecordsAPIView):
    @transaction.atomic
    def post(self, request, pk):
        document = self.document(pk, lock=True)
        require_edit(request.user, document)
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose a file."})
        version = add_version(document, upload, request.user, reason=request.data.get("change_reason", ""),
            description=request.data.get("description", ""), is_signed=str(request.data.get("is_signed", "")).lower() in {"1", "true"})
        return Response(VersionSerializer(version).data, status=201)


class TextEditorAPIView(RecordsAPIView):
    """Edit bounded UTF-8 text through the normal records version service."""
    limit = 2 * 1024 * 1024

    def editable_version(self, document, user):
        require_edit(user, document)
        ensure_mutable(document)
        if document.legal_holds.filter(released_at__isnull=True).exists():
            raise ValidationError('An active legal hold prevents editing.')
        if document.checked_out_by_id:
            raise ValidationError('Check in the document before editing it here.')
        version = get_object_or_404(document.versions, number=document.current_version)
        if Path(version.original_name).suffix.lower() != '.txt':
            raise ValidationError('The built-in editor supports UTF-8 text files only.')
        if version.size_bytes > self.limit:
            raise ValidationError('The text file exceeds the 2 MiB editing limit.')
        from SL_Records.preview import verified_bytes
        try:
            content = verified_bytes(version).decode('utf-8')
        except UnicodeDecodeError:
            raise ValidationError('This file is not valid UTF-8 text.')
        if '\x00' in content:
            raise ValidationError('This file is not plain text.')
        return version, content

    def get(self, request, pk):
        document = self.document(pk)
        version, content = self.editable_version(document, request.user)
        response = Response({'content': content, 'version': version.number, 'revision': document.revision})
        response['Cache-Control'] = 'private, no-store'
        return response

    @transaction.atomic
    def post(self, request, pk):
        document = self.document(pk, lock=True)
        version, previous = self.editable_version(document, request.user)
        if request.data.get('version') != version.number or request.data.get('revision') != document.revision:
            raise ValidationError('The document changed while you were editing. Copy your changes and reopen the latest version.')
        content = request.data.get('content')
        if not isinstance(content, str) or not content or '\x00' in content:
            raise ValidationError({'content': 'Enter nonempty plain text.'})
        try:
            body = content.encode('utf-8')
        except UnicodeEncodeError:
            raise ValidationError({'content': 'Enter valid UTF-8 text.'})
        if len(body) > self.limit:
            raise ValidationError({'content': 'Text must be 2 MiB or smaller.'})
        if content == previous:
            return Response({'unchanged': True, 'version': version.number})
        reason = str(request.data.get('reason', '')).strip()
        if not reason:
            raise ValidationError({'reason': 'Describe your changes.'})
        saved = add_version(document, SimpleUploadedFile(version.original_name, body, content_type='text/plain; charset=utf-8'), request.user, reason=reason)
        return Response({'unchanged': False, 'version': saved.number}, status=201)


class DownloadAPIView(APIView):
    """Also used by existing project attachment screens, with their existing access scope."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk, number):
        document = get_object_or_404(visible_documents(request.user), pk=pk)
        if document.record_status == "disposed":
            raise PermissionDenied("This document has completed disposition.")
        version = get_object_or_404(document.versions, number=number)
        from SL_Records.inspection import inspection_blocker
        if blocker := inspection_blocker(version):
            raise PermissionDenied(blocker)
        try:
            file = version.file.open("rb")
        except (OSError, ValueError):
            raise ValidationError("The stored file is unavailable. Contact the records custodian.")
        # Verify every retrieval, including old signed copies.
        digest = hashlib.sha256()
        for chunk in file.chunks():
            digest.update(chunk)
        if digest.hexdigest() != version.sha256:
            file.close()
            raise ValidationError("File integrity verification failed. Contact the records custodian.")
        file.seek(0)
        response = FileResponse(file, as_attachment=True, filename=version.original_name, content_type="application/octet-stream")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class DocumentActionAPIView(RecordsAPIView):
    @transaction.atomic
    def post(self, request, pk, action):
        document = self.document(pk, lock=True)
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": "Explain this records action."})
        details = {}
        privileged = {"hold": "manage_legal_hold", "release-hold": "manage_legal_hold", "retry-extraction": "change_document", "grant-access": "manage_document_access",
            "revoke-access": "manage_document_access", "approve-disposition": "dispose_document"}
        if action in privileged:
            require(request.user, privileged[action])
        else:
            require_edit(request.user, document)
        now = timezone.now()
        if action == "retry-extraction":
            require_edit(request.user, document)
            if document.record_status == "disposed":
                raise ValidationError("Disposed records cannot be indexed.")
            if "version" in request.data:
                number = serializers.IntegerField(min_value=1).run_validation(request.data["version"])
                version = get_object_or_404(document.versions, number=number)
                document.versions.filter(pk=version.pk).update(extraction_status="pending")
                details["version"] = number
            else:
                document.versions.filter(Q(extraction_status__in=["failed", "partial"]) | Q(number=document.current_version)).update(extraction_status="pending")
        elif action == "register":
            require(request.user, "register_document")
            if document.record_status != "draft":
                raise ValidationError("Only captured drafts can be registered.")
            validate_registration(document)
            document.record_status, document.registered_at = "registered", now
            set_retention(document)
        elif action == "declare":
            require(request.user, "declare_document")
            if document.record_status != "registered" or document.workflow_status not in {"approved", "published"}:
                raise ValidationError("Register the document and complete its approval workflow before declaration.")
            validate_registration(document)
            if document.checked_out_by_id:
                raise ValidationError("Check in the document before declaration.")
            document.record_status, document.declared_at = "record", now
            set_retention(document)
        elif action == "publish":
            if document.record_status != "registered" or document.workflow_status != "approved":
                raise ValidationError("Only registered, approved documents can be published.")
            document.workflow_status = "published"
        elif action == "archive":
            if document.record_status != "record":
                raise ValidationError("Declare an official record before archiving.")
            document.record_status = "archived"
        elif action in {"request-disposition", "approve-disposition"}:
            require(request.user, "dispose_document")
            if document.legal_holds.filter(released_at__isnull=True).exists():
                raise ValidationError("An active legal hold prevents disposition.")
            if not document.retention_due or document.retention_due > now.date():
                raise ValidationError("The record's retention period has not expired.")
            declaration = document.events.filter(action="declare").first()
            retention_policy = declaration.snapshot.get("retention_policy", {}) if declaration else {}
            final_action = retention_policy.get("final_action") or (document.retention_schedule.final_action if document.retention_schedule_id else None)
            if final_action != "dispose":
                raise ValidationError("This retention schedule requires preservation by archival.")
            if action == "request-disposition":
                if document.record_status not in {"record", "archived"}:
                    raise ValidationError("Only official or archived records can enter disposition.")
                document.record_status = "disposition_pending"
            else:
                if document.record_status != "disposition_pending":
                    raise ValidationError("Request disposition before approval.")
                proposed = document.events.filter(action="request-disposition").first()
                if not proposed or proposed.actor_id == request.user.pk:
                    raise ValidationError("A different authorized officer must approve disposition.")
                document.record_status = "disposed"
        elif action == "checkout":
            ensure_mutable(document)
            if document.checked_out_by_id:
                raise ValidationError("The document is already checked out.")
            document.checked_out_by, document.checked_out_at = request.user, now
        elif action == "checkin":
            if document.checked_out_by_id != request.user.pk:
                raise PermissionDenied("Only the user who checked out this document can check it in.")
            document.checked_out_by, document.checked_out_at = None, None
        elif action == "hold":
            if document.record_status == "disposed":
                raise ValidationError("A disposed record cannot accept a new hold.")
            hold = m.LegalHold.objects.create(document=document, reason=reason, placed_by=request.user)
            details["hold_id"] = hold.pk
        elif action == "release-hold":
            hold_id = serializers.IntegerField(min_value=1).run_validation(request.data.get("hold_id"))
            hold = get_object_or_404(document.legal_holds, pk=hold_id, released_at__isnull=True)
            hold.released_by, hold.released_at = request.user, now
            hold.save()
            details["hold_id"] = hold.pk
        elif action in {"grant-access", "revoke-access"}:
            from django.contrib.auth import get_user_model
            user_id = serializers.IntegerField(min_value=1).run_validation(request.data.get("user_id"))
            details["user_id"] = user_id
            if action == "grant-access":
                target = get_object_or_404(get_user_model(), pk=user_id)
                same_tenant(self.tenant, target, "user_id")
                edit = serializers.BooleanField().run_validation(request.data.get("can_edit", False))
                details["can_edit"] = edit
                m.DocumentAccess.objects.update_or_create(document=document, user=target, defaults={"can_edit": edit})
            else:
                # Revocation must also work after membership has been disabled.
                # Filter only this document's grants; do not enumerate global users.
                document.access_grants.filter(user_id=user_id).delete()
        else:
            raise ValidationError("Unknown document action.")
        document.save()
        event(document, request.user, action, reason, details=details)
        return Response(DocumentSerializer(document, context=self.context()).data)


class RegistryAPIView(RecordsAPIView):
    @transaction.atomic
    def post(self, request, pk):
        document = self.document(pk, lock=True)
        require_edit(request.user, document)
        require(request.user, "register_document")
        ensure_mutable(document)
        if document.record_status not in {"draft", "registered"}:
            raise ValidationError("Only active correspondence can be routed or dispatched.")
        if not str(request.data.get("reason", "")).strip():
            raise ValidationError({"reason": "Describe this correspondence movement."})
        entry = m.RegistryEntry.objects.filter(document=document).first()
        if request.data.get("response_document") and str(request.data["response_document"]) == str(document.pk):
            raise ValidationError({"response_document": "Choose a different response document."})
        serializer = RegistrySerializer(entry, data=request.data, partial=entry is not None, context=self.context())
        serializer.is_valid(raise_exception=True)
        entry = serializer.save(document=document)
        action = request.data.get("action", "route")
        if action not in {"route", "dispatch", "complete"}:
            raise ValidationError({"action": "Choose route, dispatch or complete."})
        if action == "dispatch":
            if entry.direction != "outgoing":
                raise ValidationError("Only outgoing correspondence can be dispatched.")
            entry.dispatched_at = timezone.now()
        if action == "complete":
            entry.completed_at = timezone.now()
        entry.save()
        if entry.assigned_to_id:
            m.DocumentAccess.objects.update_or_create(document=document, user=entry.assigned_to, defaults={"can_edit": True})
            SystemNotification.objects.create(tenant=self.tenant, recipient=entry.assigned_to,
                title=f"Correspondence: {document.reference}", message=document.title, route_path=f"/records/{document.pk}",
                category="system")
        event(document, request.user, f"registry_{action}", request.data["reason"])
        return Response(RegistrySerializer(entry, context=self.context()).data)


class LinksAPIView(RecordsAPIView):
    @transaction.atomic
    def post(self, request, pk):
        document = self.document(pk, lock=True)
        require_edit(request.user, document)
        ensure_mutable(document)
        from SL_ERP.product import includes_app
        if any(request.data.get(key) for key in ("project", "task", "milestone")):
            if not includes_app("SL_Projects"):
                raise ValidationError("Projects is not installed. Use the versioned external reference API.")
            from Platform_API.modules.projects.views import _project_scope, _task_scope, _require_project_read, _require
            from SL_Projects.models import ProjectMilestone
        if request.data.get("issue"):
            if not includes_app("SL_Ticketing"):
                raise ValidationError("Ticketing is not installed. Use the versioned external reference API.")
            from SL_Ticketing.models import Ticket
        values = {}
        for key in ("project", "task", "milestone", "issue"):
            value = request.data.get(key)
            if not value:
                continue
            if not str(value).isdigit():
                raise ValidationError({key: "Choose a numeric ID."})
            if key == "project":
                _require_project_read(request.user)
                obj = get_object_or_404(_project_scope(request.user), pk=value)
            elif key == "task":
                _require(request.user, "view_projecttask")
                obj = get_object_or_404(_task_scope(request.user), pk=value)
            elif key == "milestone":
                _require_project_read(request.user)
                obj = get_object_or_404(ProjectMilestone, pk=value, project__in=_project_scope(request.user))
            else:
                from Platform_API.modules.mixins import has_active_permission
                if not has_active_permission(request.user, "SL_Ticketing.view_ticket"):
                    raise PermissionDenied("You cannot view ticket issues.")
                obj = get_object_or_404(Ticket, tenant=self.tenant, pk=value)
            same_tenant(self.tenant, obj.project if key == "milestone" else obj, key)
            values[key] = obj
        if not values:
            raise ValidationError("Link a project, task, milestone or issue.")
        projects = {obj.project_id for key, obj in values.items() if key in {"task", "milestone"} and obj.project_id}
        if "project" in values:
            projects.add(values["project"].pk)
        if len(projects) > 1:
            raise ValidationError("All linked project items must belong to the same project.")
        if "milestone" in values and "project" not in values:
            values["project"] = values["milestone"].project
        link, _ = m.DocumentLink.objects.get_or_create(document=document, **values, purpose=str(request.data.get("purpose", ""))[:100])
        event(document, request.user, "linked", f"Linked project context {link.pk}")
        return Response({"id": link.pk}, status=201)

    @transaction.atomic
    def delete(self, request, pk, link_id):
        document = self.document(pk, lock=True)
        require_edit(request.user, document)
        ensure_mutable(document)
        link = get_object_or_404(document.links, pk=link_id)
        if not filter_work_links(list(document.links.filter(pk=link.pk).values()), request.user):
            raise PermissionDenied("You cannot remove a link to work outside your access scope.")
        link.delete()
        event(document, request.user, "unlinked", "Removed a project association; repository versions retained.")
        return Response(status=204)


class SavedSearchAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        return Response(list(m.SavedSearch.objects.filter(tenant=self.tenant, user=request.user).values("id", "name", "filters")))

    def post(self, request):
        require(request.user, "view_document")
        name = serializers.CharField(max_length=180).run_validation(request.data.get("name"))
        filters = request.data.get("filters", {})
        if not isinstance(filters, dict) or any(not isinstance(v, str) for v in filters.values()):
            raise ValidationError({"filters": "Provide search parameters as text values."})
        # Validate using the same permission-filtered query used when executing saved searches.
        filter_documents(visible_documents(request.user), filters, request.user)
        item, _ = m.SavedSearch.objects.update_or_create(tenant=self.tenant, user=request.user, name=name, defaults={"filters": filters})
        return Response({"id": item.pk, "name": name, "filters": filters}, status=201)

    def delete(self, request, pk):
        get_object_or_404(m.SavedSearch, tenant=self.tenant, user=request.user, pk=pk).delete()
        return Response(status=204)


class RegistryReportAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        qs = filter_documents(visible_documents(request.user).filter(registry__isnull=False), request.query_params, request.user)
        today = timezone.localdate()
        if request.query_params.get("download") != "csv":
            summary = qs.aggregate(
                total=Count("pk", distinct=True),
                pending=Count("pk", filter=Q(registry__completed_at__isnull=True), distinct=True),
                overdue=Count("pk", filter=Q(registry__completed_at__isnull=True, registry__due_date__lt=today), distinct=True),
                dispatched=Count("pk", filter=Q(registry__dispatched_at__isnull=False), distinct=True),
                completed=Count("pk", filter=Q(registry__completed_at__isnull=False), distinct=True),
            )
            return Response({"summary": summary, "by_direction": list(qs.order_by().values("registry__direction").annotate(count=Count("pk", distinct=True)))})
        if qs.count() > 10000:
            raise ValidationError("Narrow the report filters to 10,000 correspondence entries or fewer.")
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="correspondence-register.csv"'
        response["Cache-Control"] = "private, no-store"
        writer = csv.writer(response)
        writer.writerow(["Reference", "Title", "Direction", "Department", "Assigned officer", "Assigned department", "Response due", "Dispatched", "Completed", "Overdue", "Record status", "Confidentiality"])
        def cell(value):
            value = "" if value is None else str(value)
            # Treat spreadsheet formula prefixes as plain text in exported CSV.
            return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value
        for document in qs.select_related("registry__assigned_to"):
            entry = document.registry
            writer.writerow([cell(value) for value in [document.reference, document.title, entry.direction,
                document.department, entry.assigned_to.username if entry.assigned_to_id else "", entry.assigned_department,
                entry.due_date, entry.dispatched_at, entry.completed_at,
                "Yes" if entry.due_date and entry.due_date < today and not entry.completed_at else "No",
                document.record_status, document.confidentiality]])
        return response
