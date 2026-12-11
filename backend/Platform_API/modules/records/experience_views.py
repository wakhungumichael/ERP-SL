from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from Platform_Core.models import OrganizationMembership
from SL_Records.access import require, visible_documents
from .views import RecordsAPIView


def choice_queryset(request, tenant, kind):
    from Platform_API.modules.mixins import has_active_permission
    from Platform_Core.platform import get_active_tenant_module_slugs
    from SL_ERP.product import includes_app
    user = request.user
    if kind == "document":
        return visible_documents(user)
    if kind == "classification":
        from SL_Records.models import Classification
        return Classification.objects.filter(tenant=tenant)
    if kind == "user":
        return get_user_model().objects.filter(is_active=True, pk__in=OrganizationMembership.objects.filter(tenant=tenant, is_active=True).values("user_id"))
    active = get_active_tenant_module_slugs(tenant)
    if kind in {"project", "task", "milestone"}:
        if not includes_app("SL_Projects"):
            raise ValidationError("Projects is not installed in this product. Use an external reference for a separate product.")
        from Platform_API.modules.projects.views import _project_scope, _task_scope
        from SL_Projects.models import Project, ProjectTask, ProjectMilestone
    if kind == "issue":
        if not includes_app("SL_Ticketing"):
            raise ValidationError("Ticketing is not installed in this product. Use an external reference for a separate product.")
        from SL_Ticketing.models import Ticket
    projects_enabled = user.is_superuser or "projects-tasks" in active
    if kind == "project":
        return _project_scope(user) if projects_enabled and has_active_permission(user, "SL_Projects.view_project") else Project.objects.none()
    if kind == "task":
        permitted = any(has_active_permission(user, f"SL_Projects.{p}") for p in ["view_projecttask", "view_own_projecttask", "view_all_projecttask"])
        return _task_scope(user) if projects_enabled and permitted else ProjectTask.objects.none()
    if kind == "milestone":
        return ProjectMilestone.objects.filter(project__in=_project_scope(user)) if projects_enabled and has_active_permission(user, "SL_Projects.view_project") else ProjectMilestone.objects.none()
    if kind == "issue":
        return Ticket.objects.filter(tenant=tenant) if (user.is_superuser or "ticketing" in active) and has_active_permission(user, "SL_Ticketing.view_ticket") else Ticket.objects.none()
    raise ValidationError("Unknown choice type.")


def choice_label(kind, obj):
    if kind == "document":
        return f"{obj.reference} — {obj.title}"
    if kind == "classification":
        return f"{obj.code} — {obj.name}"
    if kind == "user":
        return obj.get_full_name() or obj.username
    if kind == "project":
        return f"{obj.code} — {obj.name}"
    if kind == "task":
        return f"{obj.number} — {obj.title}"
    if kind == "milestone":
        return obj.name
    return f"{obj.public_id} — {obj.subject}"


class ChoicesAPIView(RecordsAPIView):
    def get(self, request, kind):
        require(request.user, "view_document")
        qs = choice_queryset(request, self.tenant, kind)
        fields = {"classification": ["name", "code"], "document": ["title", "reference"], "user": ["username", "first_name", "last_name"],
                  "project": ["name", "code"], "task": ["title", "number"], "milestone": ["name"], "issue": ["subject", "public_id"]}[kind]
        selected = None
        if value := request.query_params.get("selected"):
            if not value.isdigit():
                raise ValidationError("Choose a valid selected ID.")
            obj = qs.filter(pk=value).first()
            selected = {"id": obj.pk, "label": choice_label(kind, obj)} if obj else None
        if query := request.query_params.get("q"):
            predicate = Q()
            for field in fields:
                predicate |= Q(**{f"{field}__icontains": query})
            qs = qs.filter(predicate)
        if exclude := request.query_params.get("exclude"):
            if not exclude.isdigit():
                raise ValidationError("Choose a valid excluded ID.")
            if kind == "classification":
                from SL_Records.classification import ClassificationGraph
                qs = qs.exclude(pk__in=ClassificationGraph(self.tenant).descendants([int(exclude)]))
            else:
                qs = qs.exclude(pk=exclude)
        if project := request.query_params.get("project"):
            if not project.isdigit() or kind not in {"task", "milestone"}:
                raise ValidationError("Choose a valid project filter.")
            qs = qs.filter(project_id=project)
        selected_choices = []
        if values := request.query_params.get("selected_many"):
            ids = values.split(",")
            if len(ids) > 100 or any(not value.isdigit() for value in ids):
                raise ValidationError({"selected_many": "Choose up to 100 valid IDs."})
            selected_choices = [{"id": obj.pk, "label": choice_label(kind, obj)} for obj in qs.filter(pk__in=ids).order_by("pk")]
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(qs.order_by("pk"), request)
        response = paginator.get_paginated_response([{"id": obj.pk, "label": choice_label(kind, obj)} for obj in page])
        response.data["selected"] = selected
        response.data["selected_choices"] = selected_choices
        return response


class VersionComparisonAPIView(RecordsAPIView):
    def get(self, request, pk):
        import difflib
        from itertools import islice
        from rest_framework.exceptions import PermissionDenied
        from django.shortcuts import get_object_or_404
        document = self.document(pk)
        if document.record_status == "disposed":
            raise PermissionDenied("Disposed files cannot be compared.")
        versions = []
        for key in ("before", "after"):
            value = request.query_params.get(key, "")
            if not value.isdigit():
                raise ValidationError({key: "Choose a version."})
            versions.append(get_object_or_404(document.versions, number=value))
        from SL_Records.inspection import inspection_blocker
        for version in versions:
            if blocker := inspection_blocker(version):
                raise PermissionDenied(blocker)
        left, right = versions

        def comparison_text(version):
            # Reuse indexed text where possible. For a PDF awaiting indexing,
            # read only its embedded text; OCR remains a background operation.
            if version.extraction_status in {"complete", "partial"}:
                return version.extracted_text, version.extraction_status == "partial"
            try:
                from pathlib import Path
                from SL_Records.preview import verified_bytes, office_text
                suffix = Path(version.original_name).suffix.lower()
                if suffix != ".pdf":
                    result = office_text(verified_bytes(version), suffix)
                    if result:
                        # Spreadsheet/slide previews intentionally inspect a subset.
                        value = result[0].decode("utf-8")
                        return value, suffix not in {".docx", ".odt"} or len(value) >= 200000
                    return None, False
                from io import BytesIO
                from pypdf import PdfReader
                from SL_Records.preview import verified_bytes
                reader = PdfReader(BytesIO(verified_bytes(version)))
                if reader.is_encrypted:
                    return None, False
                pages = []
                partial = len(reader.pages) > 50
                for page in islice(reader.pages, 50):
                    value = page.extract_text() or ""
                    partial = partial or not value.strip()
                    pages.append(value)
                    if sum(map(len, pages)) > 100000:
                        partial = True
                        break
                text = "\n".join(pages)
                return (text if text.strip() else None), partial
            except Exception:
                # A preview may still be available; never expose parser errors.
                return None, False

        left_text, left_partial = comparison_text(left)
        right_text, right_partial = comparison_text(right)
        if left_text is None or right_text is None:
            return Response({"diff": "", "text_available": False, "truncated": False, "changes": [], "counts": None,
                             "note": "Text is not available for both versions. Compare the previews below. Scanned pages need OCR before their words can be compared."})
        before, after = left_text[:100000], right_text[:100000]
        lines = list(islice(difflib.unified_diff(before.splitlines(), after.splitlines(), fromfile=f"Version {left.number}", tofile=f"Version {right.number}", lineterm=""), 501))
        left_lines, right_lines = before.splitlines(), after.splitlines()
        counts = {"added": 0, "removed": 0, "modified": 0}
        changes = []
        change_truncated = False
        def add_change(kind, old, new):
            nonlocal change_truncated
            counts[kind] += 1
            change_truncated = change_truncated or len(old) > 4000 or len(new) > 4000 or len(changes) >= 200
            if len(changes) < 200:
                import re
                old, new = old[:4000], new[:4000]
                left_words, right_words = re.findall(r"\s+|\w+|[^\w\s]", old), re.findall(r"\s+|\w+|[^\w\s]", new)
                segments = {"before": [], "after": []}
                for tag, a, b, c, d in difflib.SequenceMatcher(None, left_words, right_words).get_opcodes():
                    if a != b:
                        segments["before"].append({"text": "".join(left_words[a:b]), "changed": tag != "equal"})
                    if c != d:
                        segments["after"].append({"text": "".join(right_words[c:d]), "changed": tag != "equal"})
                changes.append({"type": kind, "before": old, "after": new, "segments": segments})
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left_lines, right_lines).get_opcodes():
            if tag == "equal":
                continue
            old, new = "\n".join(left_lines[i1:i2]), "\n".join(right_lines[j1:j2])
            # Very different passages are separate removals/additions, not a
            # confidently matched modification.
            if tag == "replace" and difflib.SequenceMatcher(None, old[:500], new[:500]).ratio() < 0.35:
                add_change("removed", old, "")
                add_change("added", "", new)
            else:
                add_change({"insert": "added", "delete": "removed", "replace": "modified"}[tag], old, new)
        return Response({"diff": "\n".join(lines[:500]), "text_available": True,
                         "counts": counts, "changes": changes,
                         "truncated": left_partial or right_partial or change_truncated or len(lines) > 500 or len(left_text) > 100000 or len(right_text) > 100000,
                         "note": "Text differences only. Office extraction compares document body text; headers, notes, formatting, images and signatures require visual review. Spreadsheet and slide extraction can be limited."})


class AccessExplanationAPIView(RecordsAPIView):
    def get(self, request, pk):
        from django.shortcuts import get_object_or_404
        from SL_Records.access import can_edit, project_links, can_view_classified
        from Platform_API.modules.mixins import tenant_or_403, has_active_permission
        from Platform_Core.models import WorkflowInboxItem
        from Platform_API.modules.platform.views import _active_workflow_group_ids
        document = self.document(pk)
        require(request.user, "manage_document_access")
        user_id = request.query_params.get("user", "")
        if not user_id.isdigit():
            raise ValidationError("Choose an organization user.")
        membership = get_object_or_404(OrganizationMembership.objects.select_related("user"), tenant=self.tenant, user_id=user_id, is_active=True)
        target = membership.user
        bases = []
        if tenant_or_403(target) != self.tenant and not target.is_superuser:
            return Response({"user": choice_label("user", target), "can_view": False, "can_edit": False, "bases": ["This user must select this organization workspace first."]})
        if target.is_superuser or membership.is_org_admin:
            bases.append("Organization/platform administrator")
        if document.owner_id == target.pk:
            bases.append("Document owner")
        if document.custodian_id == target.pk:
            bases.append("Records custodian")
        grant = document.access_grants.filter(user=target).first()
        if grant:
            bases.append("Explicit editor grant" if grant.can_edit else "Explicit reader grant")
        assignments = WorkflowInboxItem.objects.filter(tenant=self.tenant, module_slug="records", entity_type="document", entity_id=document.pk, status__in=["pending", "deferred"]).filter(Q(assigned_user=target) | Q(assigned_user__isnull=True, assigned_group_id__in=_active_workflow_group_ids(target)))
        if assignments.exists():
            bases.append("Current workflow assignment")
        accessible = visible_documents(target).filter(pk=document.pk)
        if document.confidentiality == "internal" and accessible.exists():
            if document.project_access_only and accessible.filter(project_links(target)).exists():
                bases.append("Authorized project/task scope")
            elif not document.project_access_only and has_active_permission(target, "SL_Records.view_document") and (not membership.branch_id or not document.branch_id or membership.branch_id == document.branch_id):
                bases.append("Internal sharing in the selected role and branch scope")
        allowed = target.is_active and accessible.exists()
        if document.role_restricted:
            bases = ["Selected role has classified document permission" if can_view_classified(target) else "Selected role does not have classified document permission"]
        return Response({"user": choice_label("user", target), "can_view": allowed, "can_edit": allowed and can_edit(target, document),
                         "bases": bases or ["No matching access basis in the current organization, branch and selected role."],
                         "note": "Revoking one explicit grant does not remove other access bases. Official records and active reviews remain protected against edits."})


class PreservationPackageAPIView(RecordsAPIView):
    def get(self, request, pk):
        from SL_Records.preservation import preservation_package
        return preservation_package(self.document(pk), request.user)


class DispositionReportAPIView(RecordsAPIView):
    def get(self, request, pk):
        from django.http import HttpResponse
        from django.core.serializers.json import DjangoJSONEncoder
        import json
        document = self.document(pk)
        require(request.user, "dispose_document")
        events = list(document.events.filter(action__in=["declare", "hold", "release-hold", "request-disposition", "approve-disposition"]).values("action", "actor__username", "created_at", "reason", "snapshot"))
        from SL_Records.access import filter_event_document_references
        filter_event_document_references(events, request.user)
        response = HttpResponse(json.dumps({"reference": document.reference, "record_status": document.record_status, "retention_due": document.retention_due, "events": events,
            "physical_destruction_performed": False, "note": "Repository disposition evidence only. Related record and work references are limited to the exporter's current access. This is not a certified physical destruction report."}, cls=DjangoJSONEncoder, indent=2), content_type="application/json")
        response["Content-Disposition"] = f'attachment; filename="record-{document.pk}-disposition-evidence.json"'
        response["Cache-Control"] = "private, no-store"
        return response
