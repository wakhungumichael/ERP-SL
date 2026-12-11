"""SIEM draft API. All data access requires an active, selected membership."""
import csv
from datetime import datetime, timedelta
import io

from django.db import transaction
from django.db.models import Count, Q, Case, When, IntegerField, Max
from django.db.models.functions import TruncHour
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from Platform_API.modules.mixins import has_active_permission
from Platform_Core.audit import log_business_event
from Platform_Core.models import OrganizationMembership
from Platform_Core.platform import get_active_tenant_module_slugs
from SL_SIEM.models import DetectionRule, Endpoint, Incident, IncidentNote, SecurityAlert, SecurityEvent, VulnerabilityFinding, WazuhVulnerabilityState, WazuhConnection, INCIDENT_STATES, SEVERITIES
from SL_SIEM.services import generate_simulation
from SL_SIEM.providers import SimulationProvider
from SL_SIEM.reporting import security_pdf


class SiemPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class Filters(serializers.Serializer):
    source = serializers.ChoiceField(choices=['simulation', 'wazuh'], default='simulation')
    hours = serializers.IntegerField(min_value=1, max_value=2160, default=24)
    severity = serializers.ChoiceField(choices=[s[0] for s in SEVERITIES] + ["unknown", ""], default="", allow_blank=True)
    search = serializers.CharField(max_length=200, default="", allow_blank=True)
    status = serializers.CharField(max_length=30, default="", allow_blank=True)
    ordering = serializers.CharField(max_length=60, default="", allow_blank=True)
    start = serializers.DateTimeField(required=False)
    end = serializers.DateTimeField(required=False)
    category = serializers.CharField(max_length=80, default="", allow_blank=True)
    agent_id = serializers.CharField(max_length=80, default="", allow_blank=True)
    username = serializers.CharField(max_length=120, default="", allow_blank=True)
    source_ip = serializers.IPAddressField(default="", allow_blank=True)
    technique = serializers.CharField(max_length=20, default="", allow_blank=True)
    department = serializers.CharField(max_length=120, default="", allow_blank=True)
    operating_system = serializers.CharField(max_length=120, default="", allow_blank=True)
    ip_address = serializers.IPAddressField(default="", allow_blank=True)
    reference = serializers.CharField(max_length=80, default="", allow_blank=True)
    software = serializers.CharField(max_length=180, default="", allow_blank=True)
    rule_code = serializers.CharField(max_length=80, default="", allow_blank=True)
    enabled = serializers.ChoiceField(choices=["true", "false", ""], default="", allow_blank=True)
    group = serializers.CharField(max_length=255, default="", allow_blank=True)
    policy = serializers.CharField(max_length=255, default="", allow_blank=True)
    fim_change = serializers.ChoiceField(choices=['', 'added', 'modified', 'deleted'], default='', allow_blank=True)
    sca_result = serializers.ChoiceField(choices=['', 'passed', 'failed', 'not_applicable', 'unknown'], default='', allow_blank=True)
    tactic = serializers.CharField(max_length=100, default='', allow_blank=True)

    def validate(self, attrs):
        start, end = attrs.get("start"), attrs.get("end")
        if start and timezone.is_naive(start):
            raise serializers.ValidationError({"start": "Include a timezone in the start time."})
        if end and timezone.is_naive(end):
            raise serializers.ValidationError({"end": "Include a timezone in the end time."})
        if start and end and start >= end:
            raise serializers.ValidationError({"end": "End time must be later than start time."})
        if start and end and end - start > timedelta(days=366):
            raise serializers.ValidationError({"end": "Choose a date range of one year or less."})
        return attrs


class SiemAPIView(APIView):
    permission_classes = [IsAuthenticated]
    read_permission = "view_securityevent"

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        from SL_SIEM.presentation import security_label
        if hasattr(response, 'data') and isinstance(response.data, dict):
            for key in ('message', 'last_test_message'):
                if isinstance(response.data.get(key), str):
                    response.data[key] = security_label(response.data[key])
            automatic = response.data.get('automatic')
            if isinstance(automatic, dict) and isinstance(automatic.get('message'), str):
                automatic['message'] = security_label(automatic['message'])
        if response.status_code >= 400 and hasattr(response, 'data'):
            def labels(value):
                if isinstance(value, dict):
                    return {key: labels(item) for key, item in value.items()}
                if isinstance(value, (list, tuple)):
                    return [labels(item) for item in value]
                return security_label(value) if isinstance(value, str) else value
            response.data = labels(response.data)
        return response

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.user.is_active:
            raise PermissionDenied("This account is inactive.")
        self.membership = OrganizationMembership.objects.select_related("tenant").filter(
            user=request.user, is_active=True, tenant__is_active=True, tenant__status="active",
        ).order_by("-is_default", "tenant__name").first()
        if not self.membership:
            raise PermissionDenied("Select an organization with an active membership to access SIEM, including platform administrators.")
        self.tenant = self.membership.tenant
        # Shared permission helpers resolve the first active membership. Refuse a
        # stale/inactive default rather than authorizing against another tenant.
        selected = OrganizationMembership.objects.filter(user=request.user, is_active=True).order_by("-is_default", "tenant__name").first()
        if selected.pk != self.membership.pk:
            raise PermissionDenied("The selected organization is inactive. Switch organizations first.")
        for key, expected in (("tenant_code", self.tenant.code), ("tenant_id", str(self.tenant.pk))):
            if request.query_params.get(key) and request.query_params[key] != expected:
                raise PermissionDenied("The requested organization is not the active workspace.")
        if "siem" not in get_active_tenant_module_slugs(self.tenant):
            raise PermissionDenied("SL SIEM is not enabled for this organization.")
        activation = self.tenant.module_activations.filter(module__slug="siem").select_related("module").first()
        if activation and (not activation.module.is_active or activation.status not in {"enabled", "trial"}
                or activation.expires_at and activation.expires_at <= timezone.now()):
            raise PermissionDenied("The SIEM activation is inactive or expired.")
        if self.read_permission:
            self.require(self.read_permission)

    def require(self, codename):
        if not has_active_permission(self.request.user, f"SL_SIEM.{codename}"):
            raise PermissionDenied("Your active role does not permit this SIEM action.")

    def audit(self, event_type, obj=None, note="", metadata=None):
        log_business_event(event_group="siem", event_type=event_type, tenant=self.tenant,
            actor=self.request.user, obj=obj, note=note, metadata=metadata or {})

    def events(self):
        return self.filtered(SecurityEvent.objects.filter(tenant=self.tenant), event_time=True)

    @property
    def synthetic(self):
        source = Filters(data=self.request.query_params)
        source.is_valid(raise_exception=True)
        return source.validated_data['source'] == 'simulation'

    def filtered(self, qs, event_time=False, apply_ordering=True):
        filters = Filters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        fields = {field.name for field in qs.model._meta.fields}
        qs = qs.filter(is_synthetic=data['source'] == 'simulation')
        if qs.model is Endpoint and data['source'] == 'wazuh':
            qs = qs.filter(inventory_present=True)
        if qs.model is Endpoint and data['group']:
            qs = qs.filter(endpoint_groups__tenant=self.tenant, endpoint_groups__name=data['group']).distinct()
        date_field = (
            "timestamp" if event_time else
            "last_seen" if qs.model is Endpoint else
            "created_at" if "created_at" in fields else
            None
        )
        if date_field and (data.get("start") or data.get("end")):
            if data.get("start"):
                qs = qs.filter(**{f"{date_field}__gte": data["start"]})
            if data.get("end"):
                qs = qs.filter(**{f"{date_field}__lte": data["end"]})
        if event_time:
            now = timezone.now()
            if not data.get("start"):
                qs = qs.filter(timestamp__gte=now - timedelta(hours=data["hours"]))
            if not data.get("end"):
                qs = qs.filter(timestamp__lte=now)
        related_fields = {
            SecurityEvent: {
                "category": "category", "agent_id": "endpoint__agent_id",
                "username": "username", "source_ip": "source_ip", "technique": "technique",
            },
            Endpoint: {
                "agent_id": "agent_id", "department": "department",
                "operating_system": "operating_system", "ip_address": "ip_address",
            },
            SecurityAlert: {
                "agent_id": "endpoint__agent_id", "department": "endpoint__department",
                "operating_system": "endpoint__operating_system", "ip_address": "endpoint__ip_address",
                "category": "rule__category", "technique": "rule__technique",
                "username": "evidence__username", "source_ip": "evidence__source_ip",
                "rule_code": "rule__code",
            },
            Incident: {
                "agent_id": "alert__endpoint__agent_id", "department": "alert__endpoint__department",
                "operating_system": "alert__endpoint__operating_system", "ip_address": "alert__endpoint__ip_address",
                "category": "alert__rule__category", "technique": "alert__rule__technique",
                "username": "alert__evidence__username", "source_ip": "alert__evidence__source_ip",
                "rule_code": "alert__rule__code",
            },
            DetectionRule: {"category": "category", "technique": "technique", "rule_code": "code"},
            VulnerabilityFinding: {
                "agent_id": "endpoint__agent_id", "department": "endpoint__department",
                "operating_system": "endpoint__operating_system", "ip_address": "endpoint__ip_address",
                "reference": "reference", "software": "software",
            },
        }
        for parameter, field in related_fields[qs.model].items():
            if data[parameter]:
                if qs.model is SecurityEvent and parameter == 'technique':
                    qs = qs.filter(Q(technique__icontains=data[parameter]) | Q(analysis_techniques__code__icontains=data[parameter])).distinct()
                    continue
                lookup = field if parameter in {"source_ip", "ip_address"} else f"{field}__icontains"
                qs = qs.filter(**{lookup: data[parameter]})
                if parameter in {"username", "source_ip"} and qs.model in {SecurityAlert, Incident}:
                    qs = qs.distinct()
        if data["enabled"] and qs.model is DetectionRule:
            qs = qs.filter(enabled=data["enabled"] == "true")
        if qs.model is SecurityEvent:
            for parameter, field in [('policy', 'analysis__sca_policy__icontains'),
                    ('fim_change', 'analysis__fim_change'), ('sca_result', 'analysis__sca_result'),
                    ('tactic', 'analysis_tactics__name')]:
                if data[parameter]:
                    qs = qs.filter(**{field: data[parameter]}).distinct()
        if data["severity"] and "severity" in fields:
            qs = qs.filter(severity=data["severity"])
        if data["status"] and "status" in fields:
            qs = qs.filter(status=data["status"])
        if data["search"]:
            value = data["search"]
            search_fields = {
                SecurityEvent: ["description", "endpoint__hostname", "username", "category", "source_ip", "technique",
                    "analysis__fim_path", "analysis__sca_policy", "analysis__sca_title", "analysis__sca_check",
                    "analysis_techniques__code", "analysis_techniques__name"],
                Endpoint: ["hostname", "agent_id", "ip_address", "department", "operating_system"],
                SecurityAlert: ["title", "endpoint__hostname", "rule__code", "explanation"],
                Incident: ["title", "alert__endpoint__hostname"],
                DetectionRule: ["name", "code", "category", "technique"],
                VulnerabilityFinding: ["reference", "software", "package_version", "description", "endpoint__hostname", "recommendation"],
            }[qs.model]
            query = Q()
            for field in search_fields:
                query |= Q(**{field + "__icontains": value})
            qs = qs.filter(query)
            if qs.model is SecurityEvent:
                qs = qs.distinct()
        ordering = data["ordering"] if apply_ordering else ""
        allowed = fields.intersection({"timestamp", "created_at", "updated_at", "hostname", "last_seen", "name", "code", "title", "status", "reference"})
        if "endpoint" in fields:
            allowed.add("endpoint__hostname")
        if qs.model is Incident:
            allowed.add("alert__endpoint__hostname")
        if "severity" in fields:
            allowed.add("severity")
        if ordering:
            if ordering.lstrip("-") not in allowed:
                raise serializers.ValidationError({"ordering": "Unsupported sort field for this register."})
            if ordering.lstrip("-") == "severity":
                qs = qs.annotate(severity_rank=Case(*[When(severity=s[0], then=i) for i, s in enumerate(SEVERITIES)], output_field=IntegerField()))
                ordering = ("-" if ordering.startswith("-") else "") + "severity_rank"
            qs = qs.order_by(ordering, "id")
        return qs

    def listing(self, qs, serializer):
        paginator = SiemPagination()
        page = paginator.paginate_queryset(qs, self.request)
        return paginator.get_paginated_response(serializer(page, many=True).data)


class EndpointSerializer(serializers.ModelSerializer):
    groups = serializers.SlugRelatedField(source='endpoint_groups', many=True, read_only=True, slug_field='name')
    class Meta:
        model = Endpoint
        exclude = ["tenant"]


class EventSerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source="endpoint.hostname", read_only=True)
    department = serializers.CharField(source="endpoint.department", read_only=True)

    class Meta:
        model = SecurityEvent
        exclude = ["tenant"]


class AlertSerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source="endpoint.hostname", read_only=True)
    rule_code = serializers.CharField(source="rule.code", read_only=True)
    evidence_count = serializers.IntegerField(read_only=True)
    incident_id = serializers.SerializerMethodField()

    def get_incident_id(self, obj):
        try:
            return str(obj.incident.pk)
        except Incident.DoesNotExist:
            return None

    class Meta:
        model = SecurityAlert
        exclude = ["tenant", "dedup_key", "evidence"]


class NoteSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.username", read_only=True, default="System")

    class Meta:
        model = IncidentNote
        fields = ["id", "created_at", "text", "from_status", "to_status", "author_name"]


class IncidentSerializer(serializers.ModelSerializer):
    notes = NoteSerializer(many=True, read_only=True)
    hostname = serializers.CharField(source="alert.endpoint.hostname", read_only=True)

    class Meta:
        model = Incident
        exclude = ["tenant"]


class RuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = DetectionRule
        exclude = ["tenant"]


class FindingSerializer(serializers.ModelSerializer):
    assigned_to_name = serializers.CharField(source='assigned_to.username', read_only=True, default='')
    hostname = serializers.CharField(source="endpoint.hostname", read_only=True)

    class Meta:
        model = VulnerabilityFinding
        exclude = ["tenant"]


class DashboardAPIView(SiemAPIView):
    def get(self, request):
        # Dashboard roles must be allowed to see every included data class.
        for codename in ("view_endpoint", "view_securityalert", "view_incident", "view_vulnerabilityfinding"):
            self.require(codename)
        events = self.events()
        endpoints = self.filtered(Endpoint.objects.filter(tenant=self.tenant), apply_ordering=False)
        alerts = self.filtered(SecurityAlert.objects.filter(tenant=self.tenant), apply_ordering=False)
        incidents = self.filtered(Incident.objects.filter(tenant=self.tenant), apply_ordering=False)
        findings = self.filtered(VulnerabilityFinding.objects.filter(tenant=self.tenant), apply_ordering=False)
        return Response({
            "tenant": {"id": self.tenant.pk, "name": self.tenant.name, "code": self.tenant.code},
            "mode": "simulation" if self.synthetic else "wazuh", "refreshed_at": timezone.now(),
            "inventory_synced_at": Endpoint.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).aggregate(value=Max('inventory_synced_at'))['value'],
            "vulnerabilities_synced_at": WazuhVulnerabilityState.objects.filter(endpoint__tenant=self.tenant).aggregate(value=Max('synced_at'))['value'] if not self.synthetic else None,
            "metrics": {"events": events.count(), "endpoints": endpoints.count(),
                "active_endpoints": endpoints.filter(status="active").count(),
                "disconnected_endpoints": endpoints.filter(status="disconnected").count(),
                "open_alerts": alerts.filter(status__in=["new", "investigating"]).count(),
                "critical_alerts": alerts.filter(severity="critical").exclude(status="dismissed").count(),
                "open_incidents": incidents.exclude(status__in=["resolved", "closed"]).count(),
                "critical_findings": findings.filter(severity="critical", status="open").count()},
            "severity": list(events.order_by().values("severity").annotate(count=Count("id"))),
            "trend": list(events.order_by().annotate(hour=TruncHour("timestamp")).values("hour").annotate(count=Count("id")).order_by("hour")),
            "categories": list(events.order_by().values("category").annotate(count=Count("id")).order_by("-count")[:8]),
            "departments": list(events.order_by().values("endpoint__department").annotate(count=Count("id")).order_by("-count")),
            "recent_events": EventSerializer(events.select_related("endpoint")[:8], many=True).data,
            "recent_alerts": AlertSerializer(alerts.select_related("endpoint", "rule", "incident").annotate(evidence_count=Count("evidence"))[:5], many=True).data,
            "definitions": {"events": "Stored events from the selected source matching the time range, search and severity filters.",
                "endpoints": "Endpoints observed in the selected source; security engine alert-derived records do not establish current agent connectivity.",
                "active_endpoints": "Endpoint records with a collected active status; unknown status is not active.",
                "disconnected_endpoints": "Endpoint records explicitly collected as disconnected; unknown status is not disconnected.",
                "open_alerts": "Selected-source alerts in New or Investigating state; independent of the event time filter.",
                "critical_alerts": "Critical selected-source alerts except dismissed alerts; detections are not confirmed attacks.",
                "open_incidents": "Selected-source incidents except Resolved and Closed; not automatically confirmed breaches.",
                "critical_findings": "Open critical findings from collected endpoint vulnerability snapshots; review collection coverage and snapshot freshness."},
        })


class EventListAPIView(SiemAPIView):
    def get(self, request):
        return self.listing(self.events().select_related("endpoint"), EventSerializer)


class EventDetailAPIView(SiemAPIView):
    def get(self, request, pk):
        event = get_object_or_404(SecurityEvent.objects.select_related("endpoint"), tenant=self.tenant, pk=pk, is_synthetic=self.synthetic)
        return Response(EventSerializer(event).data)


class EndpointListAPIView(SiemAPIView):
    read_permission = "view_endpoint"

    def get(self, request):
        return self.listing(self.filtered(Endpoint.objects.filter(tenant=self.tenant)).prefetch_related('endpoint_groups'), EndpointSerializer)


class AlertListAPIView(SiemAPIView):
    read_permission = "view_securityalert"

    def get(self, request):
        qs = SecurityAlert.objects.filter(tenant=self.tenant).select_related("endpoint", "rule", "incident").annotate(evidence_count=Count("evidence"))
        return self.listing(self.filtered(qs).order_by("-created_at", "id"), AlertSerializer)


class AlertDetailAPIView(SiemAPIView):
    read_permission = "view_securityalert"

    def get(self, request, pk):
        self.require("view_securityevent")
        alert = get_object_or_404(SecurityAlert, tenant=self.tenant, pk=pk, is_synthetic=self.synthetic)
        data = AlertSerializer(alert).data
        data["events"] = EventSerializer(alert.evidence.filter(tenant=self.tenant).select_related("endpoint")[:100], many=True).data
        return Response(data)

    def patch(self, request, pk):
        self.require("change_securityalert")
        class Input(serializers.Serializer):
            status = serializers.ChoiceField(choices=["new", "investigating", "dismissed"])
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        alert = get_object_or_404(SecurityAlert, tenant=self.tenant, pk=pk, is_synthetic=self.synthetic)
        if Incident.objects.filter(alert=alert).exists():
            raise serializers.ValidationError("An escalated alert is managed through its incident.")
        alert.status = data.validated_data["status"]
        alert.save(update_fields=["status"])
        self.audit("siem.alert.triaged", alert, note=alert.status)
        return Response(AlertSerializer(alert).data)


class SimulationAPIView(SiemAPIView):
    def post(self, request):
        self.require("add_securityevent")
        if not self.membership.is_org_admin and not request.user.is_superuser:
            raise PermissionDenied("Organization administrators generate simulation data.")
        class Input(serializers.Serializer):
            count = serializers.IntegerField(min_value=8, max_value=1000, default=240)
            scenario = serializers.ChoiceField(choices=["weekday", "weekend", "brute_force"], default="weekday")
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        result = generate_simulation(self.tenant, **data.validated_data)
        self.audit("siem.simulation.generated", metadata=result)
        return Response(result, status=201)


class IncidentListAPIView(SiemAPIView):
    read_permission = "view_incident"

    def get(self, request):
        return self.listing(self.filtered(Incident.objects.filter(tenant=self.tenant)).select_related("alert__endpoint").prefetch_related("notes__author"), IncidentSerializer)

    @transaction.atomic
    def post(self, request):
        self.require("add_incident")
        self.require("change_securityalert")
        class Input(serializers.Serializer):
            alert_id = serializers.UUIDField()
            title = serializers.CharField(max_length=250, required=False)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        alert = get_object_or_404(SecurityAlert.objects.select_for_update(), tenant=self.tenant, pk=data.validated_data["alert_id"], is_synthetic=self.synthetic)
        incident, fresh = Incident.objects.get_or_create(tenant=self.tenant, alert=alert, defaults={
            "title": data.validated_data.get("title", alert.title), "severity": alert.severity,
            "created_by": request.user, "is_synthetic": alert.is_synthetic})
        if fresh:
            alert.status = "escalated"
            alert.save(update_fields=["status"])
            IncidentNote.objects.create(tenant=self.tenant, incident=incident, author=request.user,
                text="Incident opened from alert evidence. Confirmation requires analyst investigation.", to_status="new", is_synthetic=incident.is_synthetic)
            self.audit("siem.incident.created", incident)
        return Response(IncidentSerializer(incident).data, status=201 if fresh else 200)


class IncidentDetailAPIView(SiemAPIView):
    read_permission = "view_incident"

    @transaction.atomic
    def patch(self, request, pk):
        self.require("change_incident")
        class Input(serializers.Serializer):
            status = serializers.ChoiceField(choices=[s[0] for s in INCIDENT_STATES], required=False)
            note = serializers.CharField(max_length=4000)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        incident = get_object_or_404(Incident.objects.select_for_update(), tenant=self.tenant, pk=pk, is_synthetic=self.synthetic)
        previous = incident.status
        next_status = data.validated_data.get("status", previous)
        states = [s[0] for s in INCIDENT_STATES]
        allowed = {previous}
        if previous != "closed":
            allowed.add(states[states.index(previous) + 1])
        if previous in {"closed", "resolved"}:
            allowed.add("triage")
        if next_status not in allowed:
            raise serializers.ValidationError({"status": "Move to the next lifecycle stage, or reopen a resolved/closed incident to triage."})
        incident.status = next_status
        incident.save(update_fields=["status", "updated_at"])
        IncidentNote.objects.create(tenant=self.tenant, incident=incident, author=request.user,
            text=data.validated_data["note"], from_status=previous, to_status=next_status, is_synthetic=incident.is_synthetic)
        self.audit("siem.incident.updated", incident, note=f"{previous} -> {next_status}")
        return Response(IncidentSerializer(incident).data)


class RuleListAPIView(SiemAPIView):
    read_permission = "view_detectionrule"

    def get(self, request):
        return self.listing(self.filtered(DetectionRule.objects.filter(tenant=self.tenant)), RuleSerializer)


class RuleDetailAPIView(SiemAPIView):
    read_permission = "view_detectionrule"

    def patch(self, request, pk):
        self.require("change_detectionrule")
        class Input(serializers.Serializer):
            enabled = serializers.BooleanField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        rule = get_object_or_404(DetectionRule, tenant=self.tenant, pk=pk, is_synthetic=self.synthetic)
        rule.enabled = data.validated_data["enabled"]
        rule.save(update_fields=["enabled"])
        self.audit("siem.rule.updated", rule, note=f"enabled={rule.enabled}")
        return Response(RuleSerializer(rule).data)


class FindingListAPIView(SiemAPIView):
    read_permission = "view_vulnerabilityfinding"

    def get(self, request):
        return self.listing(self.filtered(VulnerabilityFinding.objects.filter(tenant=self.tenant)).select_related("endpoint", "assigned_to"), FindingSerializer)


class ReportAPIView(SiemAPIView):
    read_permission = ""

    def get(self, request):
        datasets = {
            "events": (SecurityEvent, "Security activity report", "view_securityevent", [("Observed", "timestamp"), ("Endpoint", "endpoint__hostname"), ("Category", "category"), ("Severity", "severity"), ("Description", "description")]),
            "endpoints": (Endpoint, "Endpoint inventory report", "view_endpoint", [("Endpoint", "hostname"), ("IP address", "ip_address"), ("Operating system", "operating_system"), ("Department", "department"), ("Status", "status")]),
            "alerts": (SecurityAlert, "Security alerts report", "view_securityalert", [("Title", "title"), ("Endpoint", "endpoint__hostname"), ("Rule", "rule__code"), ("Severity", "severity"), ("Status", "status")]),
            "incidents": (Incident, "Incident register report", "view_incident", [("Title", "title"), ("Endpoint", "alert__endpoint__hostname"), ("Severity", "severity"), ("Status", "status"), ("Updated", "updated_at")]),
            "rules": (DetectionRule, "Detection rules report", "view_detectionrule", [("Rule", "name"), ("Code", "code"), ("Category", "category"), ("Severity", "severity"), ("Enabled", "enabled")]),
            "vulnerabilities": (VulnerabilityFinding, "Vulnerability findings report", "view_vulnerabilityfinding", [("Finding", "reference"), ("Endpoint", "endpoint__hostname"), ("Software", "software"), ("Version", "package_version"), ("CVSS", "cvss_score"), ("Severity", "severity"), ("Source status", "status"), ("ERP stage", "remediation_status"), ("Owner", "assigned_to__username"), ("Due", "due_date")]),
        }
        dataset = request.query_params.get("dataset", "events")
        if dataset not in datasets:
            raise serializers.ValidationError({"dataset": "Unsupported security register."})
        model, title, permission, schema = datasets[dataset]
        self.require(permission)
        qs = self.events() if dataset == "events" else self.filtered(model.objects.filter(tenant=self.tenant))
        source = 'simulation' if self.synthetic else 'wazuh'
        format = request.query_params.get("download", "csv")
        if format not in {"csv", "pdf"}:
            raise serializers.ValidationError({"download": "Choose csv or pdf."})
        def cell(value):
            if isinstance(value, datetime):
                return timezone.localtime(value).strftime("%d %b %Y %H:%M")
            if hasattr(value, 'isoformat'):
                return value.isoformat()
            return str(value) if value is not None else ""
        rows = [[cell(value) for value in row] for row in qs.values_list(*[field for _, field in schema])[:200 if format == "pdf" else 10000]]
        if format == "pdf":
            fields = {field.name for field in model._meta.fields}
            group = "severity" if "severity" in fields else "status" if "status" in fields else "enabled"
            distribution = {str(row[group]): row["count"] for row in qs.order_by().values(group).annotate(count=Count("id"))}
            filter_keys = {
                "severity", "status", "search", "source", "start", "end",
                "category", "agent_id", "username", "source_ip", "technique",
                "department", "operating_system", "ip_address", "reference",
                "software", "rule_code", "enabled",
            } | ({"hours"} if dataset == "events" else set())
            filter_text = "; ".join(f"{key}: {value}" for key, value in request.query_params.items() if key in filter_keys and value) or "All records"
            document = security_pdf(tenant=self.tenant, title=title, columns=[name for name, _ in schema], rows=rows,
                total_count=qs.count(), filters=filter_text, prepared_by=request.user.get_full_name() or request.user.username,
                distribution=distribution, synthetic=self.synthetic)
            self.audit("siem.report.exported", metadata={"dataset": dataset, "rows": len(rows), "format": "pdf", "synthetic": self.synthetic})
            response = HttpResponse(document, content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="sl-siem-{"simulation" if self.synthetic else "security"}-{dataset}.pdf"'
            return response
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["organization", *[name.lower() for name, _ in schema], "synthetic"])
        def safe(value):
            text = str(value)
            return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
        for row in rows:
            writer.writerow([safe(self.tenant.name), *[safe(value) for value in row], "TRUE" if self.synthetic else "FALSE"])
        self.audit("siem.report.exported", metadata={"dataset": dataset, "rows": len(rows), "format": "csv", "synthetic": self.synthetic})
        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="sl-siem-{"simulation" if self.synthetic else "security"}-{dataset}.csv"'
        return response


class StatusAPIView(SiemAPIView):
    read_permission = ""

    def get(self, request):
        if not any(has_active_permission(request.user, f"SL_SIEM.{permission}") for permission in ("view_securityevent", "configure_wazuh")):
            raise PermissionDenied("Your active role cannot access the SIEM integration workspace.")
        connection = WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).first()
        return Response({"mode": "source_selectable", "live_enabled": bool(connection and connection.enabled), "manual_import_available": True,
            "continuous_ingestion_available": True,
            "ai": {"enabled": False, "status": "disabled", "reason": "Disabled by organization request. No AI provider is configured and endpoint data is not transmitted for AI analysis."},
            "storage": "PostgreSQL-compatible Django ORM; imported alert observations and ERP investigations are stored separately from simulation. Full source evidence remains in security engine Indexer.",
            "modules": [
                {"name": name, "status": status, "detail": detail} for name, status, detail in [
                    ("Executive and SOC dashboards", "implemented", "Source-selectable simulation or imported security engine observations; database-backed counts and drill-downs."),
                    ("Registers and reports", "implemented", "Server-side search, filtering and sorting; paginated registers, JSON detail, PDF reports and CSV exports."),
                    ("Endpoint inventory and groups", "implemented", "Manual or background Manager snapshots read connectivity, operating system, version, cluster node and observed group memberships. Empty configured groups need a separate feed."),
                    ("Detection rules", "implemented", "Imported security engine detections and local alert enable/disable controls, plus four deterministic simulation rules. ERP edits do not deploy security engine rules."),
                    ("Incident management", "implemented", "Alert escalation, lifecycle stages and append-only API investigation notes."),
                    ("Vulnerability management", "implemented", "Bounded, read-only endpoint state snapshots; CVEs, versions, CVSS, source status, owner, due date and remediation history. Source index access and successful collection are required for live data."),
                    ("security engine integration", "implemented", "Encrypted profiles, verified HTTPS, read-only probes, manual imports and automatic alert/inventory collection with durable checkpoints, limits and backoff. Multi-node deployment acceptance remains separate."),
                    ("Continuous ingestion", "implemented", "One background worker polls alerts after 15-second pauses and inventory every 5 minutes. Active ERP screens refresh stored data every 10 seconds; failures trigger slower retries."),
                    ("Training centre", "implemented", "Benign synthetic investigation scenarios, two versioned knowledge assessments, server-calculated scores, feedback and participant-scoped completion history. Separate participant sandboxes remain deployment work."),
                    ("File integrity monitoring", "implemented", "Dedicated file-change register, before/after hashes, reported user/process evidence, source detail and filtered PDF/CSV exports."),
                    ("SCA assessment alerts", "implemented", "Searchable policy/check alert history, reported results, remediation guidance and PDF/CSV. Alert history does not establish a complete current compliance score."),
                    ("MITRE ATT&CK coverage", "implemented", "All retained technique IDs, reported names/tactics, filtered event/endpoint counts and evidence drill-down. Observations do not imply complete detection coverage."),
                    ("Complete SCA policy snapshots", "implemented", "Dedicated sca:read scope, complete policy/check pages, source scan consistency checks and current failed-check guidance. One endpoint at a time with pacing, budgets and hourly refresh targets."),
                    ("AI analysis", "disabled", "Disabled by request and flagged for a future decision. No AI provider or external endpoint-data transmission."),
                    ("Local behavior review", "implemented", "Explainable authentication comparisons against seven stored days, minimum baseline requirements, bounded evidence and append-only review notes. Manual local analysis; no AI or complete behavioral coverage claim."),
                    ("Threat intelligence", "implemented", "Organization-owned IP/SHA256 indicators, provenance, confidence, expiry, bounded exact correlation and match-review history. External feeds are not configured."),
                    ("Response playbooks", "implemented", "Versioned incident checklists, named owners and dates, independent review in the shared ERP Workflow inbox, frozen submission snapshots, withdrawal/resubmission, ordered completion evidence and audit notes. No automated endpoint commands or containment connector."),
                    ("Governance and scheduled reports", "implemented", "Audience-specific report templates, immutable snapshots, PDF/Excel/CSV, daily/weekly/monthly schedules, review notes and an owned control register. Separate ERP role permissions and local-data generation."),
                    ("Notifications", "implemented", "Personal source-scoped in-app alert inbox, severity preferences and reviewed markers. Email/SMS delivery is not configured."),
                    ("Agent management", "implemented", "Separate disabled-by-default management identity; ERP group creation, additive endpoint group assignment and agent registration. Per-action permissions, request deduplication, verified HTTPS, audit history and one-time enrollment keys. Requires a configured management account. Remote agent installation remains manual."),
                ]]})
