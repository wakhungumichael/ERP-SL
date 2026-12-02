"""Bounded operational file-plan browsing; configuration remains a separate API."""
from django.db.models import Exists, OuterRef, Q
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from Platform_API.modules.mixins import has_active_permission
from SL_Records.access import require, visible_documents
from SL_Records.models import Classification
from SL_Records.classification import ClassificationGraph
from .views import RecordsAPIView


class FilePlanAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "view_document")
        qs = Classification.objects.filter(tenant=self.tenant)
        # Operational users may browse visible document locations and their
        # ancestors, without learning the names of restricted sibling folders.
        graph = ClassificationGraph(self.tenant)
        if not has_active_permission(request.user, "SL_Records.manage_record_configuration"):
            allowed = set(visible_documents(request.user).exclude(classification=None).values_list("classification_id", flat=True))
            allowed = graph.ancestors(allowed)
            qs = qs.filter(pk__in=allowed)
        selected_choice = None
        if value := request.query_params.get("selected_choice"):
            if not value.isdigit():
                raise ValidationError({"selected_choice": "Choose a valid location."})
            node = qs.filter(pk=value).first()
            if node:
                selected_choice = {"id": node.pk, "label": f"{node.code} — {node.name}"}
        path = []
        if selected := request.query_params.get("selected"):
            if not selected.isdigit():
                raise ValidationError({"selected": "Choose a valid location."})
            # Resolve the breadcrumb through the same visibility-filtered locations.
            location = qs.filter(pk=selected).first()
            seen = set()
            while location is not None and location.pk not in seen:
                seen.add(location.pk)
                path.append({"id": location.pk, "name": location.name})
                location = qs.filter(pk=location.parent_id).first() if location.parent_id else None
            path.reverse()
            qs = qs.filter(pk=selected)
        elif query := request.query_params.get("q", "").strip():
            qs = qs.filter(Q(name__icontains=query[:200]) | Q(code__icontains=query[:200]))
        elif request.query_params.get("scope") != "all":
            parent = request.query_params.get("parent", "")
            if parent and not parent.isdigit():
                raise ValidationError({"parent": "Choose a valid parent location."})
            qs = qs.filter(Q(parent_id=int(parent)) | Q(additional_parents=int(parent))).distinct() if parent else qs.filter(parent=None, additional_parents=None)
        children = Classification.objects.filter(Q(parent_id=OuterRef("pk")) | Q(additional_parents=OuterRef("pk")), tenant=self.tenant)
        # Children must satisfy the same visibility rule as the returned rows.
        if not has_active_permission(request.user, "SL_Records.manage_record_configuration"):
            children = children.filter(pk__in=allowed)
        qs = qs.annotate(has_children=Exists(children)).order_by("name", "pk")
        paginator = PageNumberPagination()
        paginator.page_size = 50
        paginator.page_size_query_param = "page_size"
        paginator.max_page_size = 100
        page = paginator.paginate_queryset(qs, request)
        data = [{"id": n.pk, "name": n.name, "code": n.code,
                 "parent": n.parent_id, "parents": sorted(graph.parents[n.pk]), "has_children": n.has_children,
                 "data_class": n.data_class_id} for n in page]
        response = paginator.get_paginated_response(data)
        response.data["selected"] = selected_choice
        if selected:
            response.data["path"] = path
            response.data["locations"] = graph.locations(int(selected)) if path else []
        return response
