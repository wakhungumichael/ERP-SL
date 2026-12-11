from types import SimpleNamespace
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from rest_framework.throttling import UserRateThrottle
from Platform_API.modules.mixins import has_active_permission
from SL_SIEM.models import (SecurityReport, SecurityReportRun, SecurityReportReview, SecurityReportSchedule,
    SecurityControl, SecurityControlNote)
from SL_SIEM.report_engine import TEMPLATES, SCOPE_FIELDS, ReportError, check_configuration, compile_report, finish_run
from SL_SIEM.report_schedules import next_due
from SL_SIEM.report_documents import report_csv, report_xlsx, report_pdf
from .views import SiemAPIView


class ReportThrottle(UserRateThrottle):
    scope = 'siem_reporting'
    rate = '6/min'


class ReportInput(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    template = serializers.ChoiceField(choices=list(TEMPLATES))
    source = serializers.ChoiceField(choices=['wazuh', 'simulation'])
    period_days = serializers.IntegerField(min_value=1, max_value=90, default=7)
    filters = serializers.DictField(child=serializers.CharField(max_length=255, allow_blank=True), default=dict)
    shared = serializers.BooleanField(default=False)

    def validate(self, data):
        try:
            check_configuration(data['template'], data['period_days'], data['filters'])
        except ReportError as error:
            raise serializers.ValidationError(str(error)) from None
        return data


class DefinitionSerializer(serializers.ModelSerializer):
    source = serializers.SerializerMethodField()
    author = serializers.CharField(source='created_by.username', default='Deleted user')
    class Meta:
        model = SecurityReport
        fields = ['id', 'name', 'template', 'source', 'period_days', 'filters', 'shared', 'author', 'created_at', 'updated_at']
    def get_source(self, obj):
        return 'simulation' if obj.is_synthetic else 'wazuh'


class ReviewSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.username', default='Deleted user')
    class Meta:
        model = SecurityReportReview
        fields = ['id', 'decision', 'note', 'author_name', 'created_at']


class RunSerializer(serializers.ModelSerializer):
    source = serializers.SerializerMethodField()
    author = serializers.CharField(source='created_by.username', default='Deleted user')
    class Meta:
        model = SecurityReportRun
        fields = ['id', 'title', 'template', 'source', 'shared', 'status', 'author', 'created_at', 'finished_at', 'digest', 'message']
    def get_source(self, obj):
        return 'simulation' if obj.is_synthetic else 'wazuh'


class ReportsBase(SiemAPIView):
    read_permission = 'view_securityreport'

    def templates(self):
        return [key for key, value in TEMPLATES.items() if all(has_active_permission(self.request.user,
            'SL_SIEM.'+permission) for permission in value['permissions'])]

    def require_template(self, template):
        if template not in TEMPLATES:
            raise serializers.ValidationError('Unknown report template.')
        for permission in TEMPLATES[template]['permissions']:
            self.require(permission)

    def visible(self, qs):
        qs = qs.filter(tenant=self.tenant, is_synthetic=self.synthetic)
        if not (self.membership.is_org_admin or self.request.user.is_superuser):
            qs = qs.filter(Q(created_by=self.request.user) | Q(shared=True))
        return qs

    def definition(self, pk, edit=False):
        report = get_object_or_404(self.visible(SecurityReport.objects.select_related('tenant', 'created_by')), pk=pk)
        self.require_template(report.template)
        if edit and not (report.created_by_id == self.request.user.pk or self.membership.is_org_admin or self.request.user.is_superuser):
            raise PermissionDenied('Only the report owner or organization administrator can change its settings.')
        return report

    def configuration(self, body):
        data = ReportInput(data=body)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if (values.pop('source') == 'simulation') != self.synthetic:
            raise serializers.ValidationError('The report source must match the selected workspace source.')
        self.require_template(values['template'])
        if values.get('shared'):
            self.require('share_securityreport')
        return values


class ReportCatalogAPIView(ReportsBase):
    def get(self, request):
        return Response({'templates': [{'key': key, **TEMPLATES[key]} for key in self.templates()],
            'scope_fields': list(SCOPE_FIELDS), 'period_limits': [1, 90], 'formats': ['pdf', 'xlsx', 'csv'],
            'scheduling': 'Scheduled snapshots appear in this organization’s report history.',
            'detail_row_limit': 100, 'group_row_limit': 20})


class ReportDefinitionsAPIView(ReportsBase):
    def get(self, request):
        return self.listing(self.visible(SecurityReport.objects.select_related('created_by')).filter(template__in=self.templates()), DefinitionSerializer)

    def post(self, request):
        self.require('add_securityreport')
        values = self.configuration(request.data)
        report = SecurityReport.objects.create(tenant=self.tenant, created_by=request.user,
            is_synthetic=self.synthetic, **values)
        self.audit('siem.report.definition_created', report, metadata={'template': report.template, 'shared': report.shared})
        return Response(DefinitionSerializer(report).data, status=201)


class ReportDefinitionDetailAPIView(ReportsBase):
    def patch(self, request, pk):
        self.require('change_securityreport')
        report = self.definition(pk, edit=True)
        class Input(serializers.Serializer):
            name = serializers.CharField(max_length=160, required=False)
            period_days = serializers.IntegerField(min_value=1, max_value=90, required=False)
            filters = serializers.DictField(child=serializers.CharField(max_length=255, allow_blank=True), required=False)
            shared = serializers.BooleanField(required=False)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        if data.validated_data.get('shared') is True:
            self.require('share_securityreport')
        try:
            check_configuration(report.template, data.validated_data.get('period_days', report.period_days), data.validated_data.get('filters', report.filters))
        except ReportError as error:
            raise serializers.ValidationError(str(error)) from None
        for key, value in data.validated_data.items():
            setattr(report, key, value)
        report.save()
        self.audit('siem.report.definition_updated', report)
        return Response(DefinitionSerializer(report).data)


class ReportPreviewAPIView(ReportsBase):
    def get_throttles(self):
        return [ReportThrottle()]

    def get(self, request):
        return self.preview(request.query_params)

    def post(self, request):
        return self.preview(request.data)

    def preview(self, body):
        values = self.configuration(body)
        report = SimpleNamespace(tenant=self.tenant, is_synthetic=self.synthetic, **values)
        try:
            return Response(compile_report(report, self.request.user))
        except ReportError as error:
            raise serializers.ValidationError(str(error)) from None


class ReportRunsAPIView(ReportsBase):
    def get_throttles(self):
        return [ReportThrottle()] if self.request.method == 'POST' else []

    def get(self, request):
        self.require('view_securityreportrun')
        return self.listing(self.visible(SecurityReportRun.objects.select_related('created_by')).filter(template__in=self.templates()), RunSerializer)

    def post(self, request):
        self.require('add_securityreportrun')
        if request.data.get('report_id'):
            class Input(serializers.Serializer):
                report_id = serializers.UUIDField()
            data = Input(data=request.data)
            data.is_valid(raise_exception=True)
            report = self.definition(data.validated_data['report_id'])
        else:
            report = SimpleNamespace(tenant=self.tenant, pk=None, is_synthetic=self.synthetic, **self.configuration(request.data))
        run = SecurityReportRun.objects.create(tenant=self.tenant, report=report if report.pk else None,
            title=report.name, template=report.template, shared=report.shared, created_by=request.user, is_synthetic=report.is_synthetic)
        try:
            run = finish_run(run, report, request.user)
        except ReportError as error:
            return Response({'id': str(run.pk), 'message': str(error)}, status=409)
        return Response({**RunSerializer(run).data, 'payload': run.payload, 'reviews': []}, status=201)


class ReportRunDetailAPIView(ReportsBase):
    def run(self, pk):
        self.require('view_securityreportrun')
        run = get_object_or_404(self.visible(SecurityReportRun.objects.select_related('created_by')), pk=pk)
        self.require_template(run.template)
        return run

    def get(self, request, pk):
        run = self.run(pk)
        format = request.query_params.get('download')
        if not format:
            return Response({**RunSerializer(run).data, 'payload': run.payload,
                'reviews': ReviewSerializer(run.reviews.select_related('author'), many=True).data})
        self.require('export_securityreport')
        if run.status != 'ready':
            raise serializers.ValidationError('Only completed report snapshots can be downloaded.')
        if format == 'pdf':
            data, kind = report_pdf(run.payload, run.digest), 'application/pdf'
        elif format == 'xlsx':
            data, kind = report_xlsx(run.payload, run.digest), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        elif format == 'csv':
            try:
                data = report_csv(run.payload, run.digest, request.query_params.get('section', 'metrics'))
            except ValueError as error:
                raise serializers.ValidationError(str(error)) from None
            kind = 'text/csv; charset=utf-8'
        else:
            raise serializers.ValidationError('Choose PDF, Excel or CSV.')
        self.audit('siem.report.snapshot_downloaded', run, metadata={'format': format, 'digest': run.digest})
        response = HttpResponse(data, content_type=kind)
        response['Content-Disposition'] = f'attachment; filename="sl-siem-{run.template}-{run.pk}.{format}"'
        return response

    def post(self, request, pk):
        run = self.run(pk)
        self.require('add_securityreportreview')
        if run.status != 'ready':
            raise serializers.ValidationError('Complete the report before recording a review.')
        class Input(serializers.Serializer):
            decision = serializers.ChoiceField(choices=['reviewed', 'changes_requested'])
            note = serializers.CharField(max_length=4000)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        review = SecurityReportReview.objects.create(tenant=self.tenant, run=run, author=request.user,
            is_synthetic=run.is_synthetic, **data.validated_data)
        self.audit('siem.report.review_recorded', run, metadata={'decision': review.decision})
        return Response(ReviewSerializer(review).data, status=201)


class ScheduleSerializer(serializers.ModelSerializer):
    report_name = serializers.CharField(source='report.name')
    class Meta:
        model = SecurityReportSchedule
        fields = ['id', 'report', 'report_name', 'cadence', 'timezone_name', 'hour', 'weekday', 'monthday',
            'enabled', 'next_run_at', 'last_run_at', 'status', 'message']


class ScheduleInput(serializers.Serializer):
    report_id = serializers.UUIDField(required=False)
    cadence = serializers.ChoiceField(choices=['daily', 'weekly', 'monthly'], default='weekly')
    timezone_name = serializers.CharField(max_length=80, default='Africa/Nairobi')
    hour = serializers.IntegerField(min_value=0, max_value=23, default=8)
    weekday = serializers.IntegerField(min_value=0, max_value=6, default=0)
    monthday = serializers.IntegerField(min_value=1, max_value=28, default=1)
    enabled = serializers.BooleanField(default=True)


class ReportSchedulesAPIView(ReportsBase):
    def get(self, request):
        self.require('view_securityreportschedule')
        visible_reports = self.visible(SecurityReport.objects.all()).filter(template__in=self.templates())
        return self.listing(SecurityReportSchedule.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic,
            report__in=visible_reports).select_related('report'), ScheduleSerializer)

    def post(self, request):
        self.require('add_securityreportschedule')
        self.require('add_securityreportrun')
        data = ScheduleInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if not values.get('report_id'):
            raise serializers.ValidationError('Save a report definition before scheduling it.')
        report = self.definition(values.pop('report_id'), edit=True)
        # A schedule always runs with its owner's explicit organization membership.
        if report.created_by_id != request.user.pk:
            raise serializers.ValidationError('Create an owned copy of this report to schedule it under your access.')
        try:
            following = next_due(**{key: value for key, value in values.items() if key != 'enabled'})
        except ReportError as error:
            raise serializers.ValidationError(str(error)) from None
        with transaction.atomic():
            type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
            if SecurityReportSchedule.objects.filter(tenant=self.tenant, enabled=True).count() >= 20:
                raise serializers.ValidationError('Pause an existing schedule before adding another. The organization limit is 20 active schedules.')
            schedule = SecurityReportSchedule.objects.create(tenant=self.tenant, report=report, membership=self.membership,
                next_run_at=following, is_synthetic=report.is_synthetic, **values)
        self.audit('siem.report.schedule_created', schedule, metadata={'cadence': schedule.cadence})
        return Response(ScheduleSerializer(schedule).data, status=201)


class ReportScheduleDetailAPIView(ReportsBase):
    @transaction.atomic
    def patch(self, request, pk):
        self.require('change_securityreportschedule')
        schedule = get_object_or_404(SecurityReportSchedule.objects.select_related('report'),
            tenant=self.tenant, is_synthetic=self.synthetic, pk=pk)
        self.definition(schedule.report_id, edit=True)
        class Input(serializers.Serializer):
            enabled = serializers.BooleanField()
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        if data.validated_data['enabled']:
            self.require('add_securityreportrun')
            type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
            if SecurityReportSchedule.objects.filter(tenant=self.tenant, enabled=True).exclude(pk=schedule.pk).count() >= 20:
                raise serializers.ValidationError('The organization already has 20 active report schedules.')
        schedule.enabled = data.validated_data['enabled']
        schedule.status = 'waiting' if schedule.enabled else 'paused'
        schedule.save(update_fields=['enabled', 'status'])
        self.audit('siem.report.schedule_toggled', schedule, metadata={'enabled': schedule.enabled})
        return Response(ScheduleSerializer(schedule).data)
