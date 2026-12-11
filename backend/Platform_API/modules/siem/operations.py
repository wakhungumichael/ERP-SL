from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from SL_SIEM.models import (ThreatIndicator, ThreatMatch, ThreatMatchNote, BehaviorFinding, BehaviorNote,
    ResponsePlan, ResponseTask, ResponseNote, Incident)
from SL_SIEM.operations import indicator_value, correlate_indicators, analyze_behavior, PLAYBOOKS, AnalysisError
from Platform_Core.models import OrganizationMembership
from Platform_API.modules.mixins import has_active_permission
from .views import SiemAPIView
from .reports import ReportThrottle


class IndicatorSerializer(serializers.ModelSerializer):
    class Meta:
        model = ThreatIndicator
        fields = ['id', 'kind', 'value', 'title', 'provenance', 'confidence', 'expires_at', 'enabled', 'created_at', 'updated_at']


class IndicatorInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['ip', 'sha256'])
    value = serializers.CharField(max_length=255)
    title = serializers.CharField(max_length=200)
    provenance = serializers.CharField(max_length=255)
    confidence = serializers.ChoiceField(choices=['low', 'medium', 'high'], default='low')
    expires_at = serializers.DateTimeField(allow_null=True, default=None)
    enabled = serializers.BooleanField(default=True)
    def validate(self, data):
        try:
            data['value'] = indicator_value(data['kind'], data['value'])
        except AnalysisError as error:
            raise serializers.ValidationError(str(error)) from None
        return data


class IndicatorsAPIView(SiemAPIView):
    read_permission = 'view_threatindicator'
    def get(self, request):
        qs = ThreatIndicator.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic)
        search = request.query_params.get('search', '').strip()[:200]
        if search:
            qs = qs.filter(Q(value__icontains=search) | Q(title__icontains=search) | Q(provenance__icontains=search))
        return self.listing(qs, IndicatorSerializer)

    @transaction.atomic
    def post(self, request):
        self.require('add_threatindicator')
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        data = IndicatorInput(data=request.data); data.is_valid(raise_exception=True)
        values = data.validated_data
        if ThreatIndicator.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic, kind=values['kind'], value=values['value']).exists():
            raise serializers.ValidationError('This indicator already exists in the selected source.')
        if ThreatIndicator.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic, enabled=True).count() >= 1000:
            raise serializers.ValidationError('Disable or expire older entries before adding more active indicators. The active limit is 1,000.')
        indicator = ThreatIndicator.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, created_by=request.user, **values)
        self.audit('siem.indicator.created', indicator)
        return Response(IndicatorSerializer(indicator).data, status=201)


class IndicatorDetailAPIView(IndicatorsAPIView):
    @transaction.atomic
    def patch(self, request, pk):
        self.require('change_threatindicator')
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        indicator = get_object_or_404(ThreatIndicator.objects.select_for_update(), pk=pk, tenant=self.tenant, is_synthetic=self.synthetic)
        class Input(serializers.Serializer):
            enabled = serializers.BooleanField()
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        if data.validated_data['enabled'] and not indicator.enabled and ThreatIndicator.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic, enabled=True).count() >= 1000:
            raise serializers.ValidationError('The active indicator limit is 1,000.')
        indicator.enabled = data.validated_data['enabled']; indicator.save(update_fields=['enabled', 'updated_at'])
        self.audit('siem.indicator.toggled', indicator, metadata={'enabled': indicator.enabled})
        return Response(IndicatorSerializer(indicator).data)


class MatchSerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source='event.endpoint.hostname')
    observed_at = serializers.DateTimeField(source='event.timestamp')
    notes = serializers.SerializerMethodField()
    class Meta:
        model = ThreatMatch
        fields = ['id', 'hostname', 'observed_at', 'event_id', 'matched_field', 'indicator_snapshot', 'status', 'created_at', 'notes']
    def get_notes(self, obj):
        return [{'id': str(note.pk), 'text': note.text, 'from_status': note.from_status, 'to_status': note.to_status,
            'created_at': note.created_at, 'author': note.author.username if note.author else 'Deleted user'} for note in obj.notes.all()]


class MatchesAPIView(SiemAPIView):
    read_permission = 'view_threatmatch'
    def get(self, request):
        self.require('view_securityevent')
        qs = ThreatMatch.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('event__endpoint').prefetch_related('notes__author')
        return self.listing(qs, MatchSerializer)


class MatchDetailAPIView(MatchesAPIView):
    @transaction.atomic
    def patch(self, request, pk):
        self.require('view_securityevent'); self.require('change_threatmatch')
        match = get_object_or_404(ThreatMatch.objects.select_for_update(), tenant=self.tenant, is_synthetic=self.synthetic, pk=pk)
        class Input(serializers.Serializer):
            status = serializers.ChoiceField(choices=['new', 'triaged', 'false_positive', 'escalated'])
            note = serializers.CharField(max_length=4000)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        previous = match.status; match.status = data.validated_data['status']; match.save(update_fields=['status', 'updated_at'])
        ThreatMatchNote.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, match=match, author=request.user,
            text=data.validated_data['note'], from_status=previous, to_status=match.status)
        self.audit('siem.indicator.match_reviewed', match, metadata={'status': match.status})
        return Response(MatchSerializer(match).data)


class CorrelateAPIView(SiemAPIView):
    read_permission = 'view_threatindicator'
    def get_throttles(self): return [ReportThrottle()]
    def post(self, request):
        self.require('correlate_threatindicator'); self.require('view_securityevent'); self.require('view_threatmatch')
        class Input(serializers.Serializer):
            hours = serializers.IntegerField(min_value=1, max_value=168, default=24)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        try:
            return Response(correlate_indicators(self.tenant, synthetic=self.synthetic, actor=request.user, **data.validated_data))
        except AnalysisError as error:
            raise serializers.ValidationError(str(error)) from None


class BehaviorSerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source='endpoint.hostname')
    notes = serializers.SerializerMethodField()
    class Meta:
        model = BehaviorFinding
        fields = ['id', 'hostname', 'principal', 'kind', 'window_start', 'window_end', 'title', 'explanation', 'evidence', 'status', 'created_at', 'notes']
    def get_notes(self, obj):
        return [{'id': str(note.pk), 'text': note.text, 'status': note.to_status, 'created_at': note.created_at,
            'author': note.author.username if note.author else 'Deleted user'} for note in obj.notes.all()]


class BehaviorAPIView(SiemAPIView):
    read_permission = 'view_behaviorfinding'
    def get(self, request):
        self.require('view_securityevent')
        qs = BehaviorFinding.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('endpoint').prefetch_related('notes__author')
        search = request.query_params.get('search', '').strip()[:200]
        if search: qs = qs.filter(Q(principal__icontains=search) | Q(endpoint__hostname__icontains=search) | Q(title__icontains=search))
        return self.listing(qs, BehaviorSerializer)
    def get_throttles(self): return [ReportThrottle()] if self.request.method == 'POST' else []
    def post(self, request):
        self.require('view_securityevent'); self.require('run_behavioranalysis')
        try:
            return Response(analyze_behavior(self.tenant, synthetic=self.synthetic, actor=request.user))
        except AnalysisError as error:
            raise serializers.ValidationError(str(error)) from None


class BehaviorDetailAPIView(BehaviorAPIView):
    @transaction.atomic
    def patch(self, request, pk):
        self.require('view_securityevent'); self.require('change_behaviorfinding')
        finding = get_object_or_404(BehaviorFinding.objects.select_for_update(), tenant=self.tenant, is_synthetic=self.synthetic, pk=pk)
        class Input(serializers.Serializer):
            status = serializers.ChoiceField(choices=['new', 'triaged', 'benign', 'escalated'])
            note = serializers.CharField(max_length=4000)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        previous = finding.status; finding.status = data.validated_data['status']; finding.save(update_fields=['status', 'updated_at'])
        BehaviorNote.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, finding=finding,
            author=request.user, text=data.validated_data['note'], from_status=previous, to_status=finding.status)
        self.audit('siem.behavior.reviewed', finding, metadata={'status': finding.status})
        return Response(BehaviorSerializer(finding).data)


class TaskSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source='owner.username', default='Unassigned')
    class Meta:
        model = ResponseTask
        fields = ['id', 'position', 'title', 'guidance', 'owner', 'owner_name', 'due_date', 'status', 'completion_evidence', 'completed_at']


class PlanSerializer(serializers.ModelSerializer):
    tasks = TaskSerializer(many=True, read_only=True)
    creator = serializers.CharField(source='created_by.username', default='Deleted user')
    approver = serializers.CharField(source='approved_by.username', default='Not approved')
    notes = serializers.SerializerMethodField()
    approval = serializers.SerializerMethodField()
    class Meta:
        model = ResponsePlan
        fields = ['id', 'incident_id', 'template', 'template_version', 'title', 'status', 'creator', 'created_by_id', 'approver', 'approved_at', 'created_at', 'tasks', 'notes', 'approval']
    def get_approval(self, obj):
        approval = next(iter(obj.approval_requests.all()), None)
        if not approval:
            return None
        return {'id': approval.pk, 'status': approval.status, 'inbox_item_id': approval.inbox_item_id,
            'reviewer_id': approval.reviewer_id, 'reviewer': approval.reviewer.username if approval.reviewer else 'Deleted user',
            'submitted_by_id': approval.submitted_by_id, 'created_at': approval.created_at,
            'decided_at': approval.decided_at, 'snapshot_sha256': approval.snapshot_sha256}
    def get_notes(self, obj):
        return [{'id': str(note.pk), 'text': note.text, 'action': note.action, 'created_at': note.created_at,
            'author': note.author.username if note.author else 'Deleted user'} for note in obj.notes.all()]


def active_owner(tenant, pk):
    if pk is not None and not OrganizationMembership.objects.filter(tenant=tenant, user_id=pk, is_active=True, user__is_active=True).exists():
        raise serializers.ValidationError('Choose an active owner in this organization.')


class PlansAPIView(SiemAPIView):
    read_permission = 'view_responseplan'
    def plans(self):
        self.require('view_incident')
        return ResponsePlan.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('created_by', 'approved_by').prefetch_related('tasks__owner', 'notes__author', 'approval_requests__reviewer')
    def get(self, request):
        response = self.listing(self.plans(), PlanSerializer)
        response.data['templates'] = [{'key': key, 'title': value['title'], 'version': value['version']} for key, value in PLAYBOOKS.items()]
        response.data['members'] = list(OrganizationMembership.objects.filter(tenant=self.tenant, is_active=True,
            user__is_active=True).values('user_id', 'user__username')[:500]) if has_active_permission(request.user, 'SL_SIEM.change_responsetask') else []
        from SL_SIEM.workflows import reviewers
        response.data['reviewers'] = reviewers(self.tenant, exclude_user=request.user) if (
            has_active_permission(request.user, 'SL_SIEM.change_responseplan')
            and has_active_permission(request.user, 'Platform_Core.forward_workflow')) else []
        return response
    @transaction.atomic
    def post(self, request):
        self.require('view_incident'); self.require('add_responseplan')
        class Input(serializers.Serializer):
            incident_id = serializers.UUIDField()
            template = serializers.ChoiceField(choices=list(PLAYBOOKS))
            note = serializers.CharField(max_length=4000)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        incident = get_object_or_404(Incident, pk=data.validated_data['incident_id'], tenant=self.tenant, is_synthetic=self.synthetic)
        if incident.status in ('resolved', 'closed'):
            raise serializers.ValidationError('Choose an active investigation for response planning.')
        template = PLAYBOOKS[data.validated_data['template']]
        plan = ResponsePlan.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, incident=incident,
            template=data.validated_data['template'], template_version=template['version'], title=template['title'], created_by=request.user)
        ResponseTask.objects.bulk_create([ResponseTask(plan=plan, position=index+1, title=title, guidance=guidance)
            for index, (title, guidance) in enumerate(template['steps'])])
        ResponseNote.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, plan=plan, author=request.user,
            text=data.validated_data['note'], action='created')
        self.audit('siem.response.plan_created', plan)
        return Response(PlanSerializer(plan).data, status=201)


class PlanDetailAPIView(PlansAPIView):
    def get(self, request, pk):
        return Response(PlanSerializer(get_object_or_404(self.plans(), pk=pk)).data)

    @transaction.atomic
    def patch(self, request, pk):
        self.require('view_incident')
        class Input(serializers.Serializer):
            action = serializers.ChoiceField(choices=['approve', 'cancel', 'task', 'submit', 'withdraw'])
            note = serializers.CharField(max_length=4000)
            reviewer = serializers.IntegerField(required=False, min_value=1)
            task_id = serializers.UUIDField(required=False)
            owner = serializers.IntegerField(required=False, allow_null=True)
            due_date = serializers.DateField(required=False, allow_null=True)
            status = serializers.ChoiceField(choices=['pending', 'completed'], required=False)
            evidence = serializers.CharField(max_length=8000, required=False, allow_blank=True)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        values = data.validated_data
        if values['action'] == 'withdraw':
            from SL_SIEM.workflows import withdraw
            plan = get_object_or_404(ResponsePlan, tenant=self.tenant, is_synthetic=self.synthetic, pk=pk)
            withdraw(plan, request.user, values['note'])
            return Response(PlanSerializer(plan).data)
        plan = get_object_or_404(ResponsePlan.objects.select_for_update(), tenant=self.tenant, is_synthetic=self.synthetic, pk=pk)
        if values['action'] == 'submit':
            from SL_SIEM.workflows import submit
            submit(plan, request.user, values.get('reviewer'), values['note'])
            return Response(PlanSerializer(plan).data)
        if plan.approval_requests.filter(status='pending').exists():
            raise serializers.ValidationError('This plan is awaiting ERP workflow review. Withdraw the submission before editing or cancelling it.')
        if values['action'] == 'approve':
            self.require('approve_responseplan')
            if plan.approval_requests.exists():
                raise serializers.ValidationError('Review submitted plans through the shared ERP Workflow inbox.')
            if plan.created_by_id == request.user.pk:
                raise serializers.ValidationError('Another authorized organization member must approve this response plan.')
            if plan.status != 'draft': raise serializers.ValidationError('Only a draft plan can be approved.')
            if plan.tasks.filter(Q(owner__isnull=True) | Q(due_date__isnull=True)).exists():
                raise serializers.ValidationError('Assign an owner and due date to each response step before approval.')
            for owner in plan.tasks.values_list('owner_id', flat=True):
                active_owner(self.tenant, owner)
            plan.status, plan.approved_by, plan.approved_at = 'approved', request.user, timezone.now()
        elif values['action'] == 'cancel':
            self.require('change_responseplan')
            if plan.status in ('completed', 'cancelled'): raise serializers.ValidationError('This plan is already finished.')
            plan.status = 'cancelled'
        else:
            self.require('change_responsetask')
            if plan.status in ('completed', 'cancelled'): raise serializers.ValidationError('This plan is already finished.')
            task = get_object_or_404(ResponseTask.objects.select_for_update(), plan=plan, pk=values.get('task_id'))
            if 'owner' in values:
                if plan.status != 'draft': raise serializers.ValidationError('Owner assignments are fixed by approval. Create a new plan for changed responsibility.')
                active_owner(self.tenant, values['owner']); task.owner_id = values['owner']
            if 'due_date' in values:
                if plan.status != 'draft': raise serializers.ValidationError('Due dates are fixed by approval.')
                task.due_date = values['due_date']
            if 'status' in values:
                if plan.status == 'draft': raise serializers.ValidationError('Approve the plan before completing response steps.')
                if values['status'] != 'completed' or task.status == 'completed': raise serializers.ValidationError('Completed response evidence is preserved; record further context as a plan note.')
                if not values.get('evidence', '').strip(): raise serializers.ValidationError('Document completion evidence and the approved action reference.')
                if task.owner_id is None:
                    raise serializers.ValidationError('This step no longer has an active owner. Cancel this plan and create a reviewed replacement.')
                if plan.tasks.filter(position__lt=task.position).exclude(status='completed').exists(): raise serializers.ValidationError('Complete earlier response steps first.')
                active_owner(self.tenant, task.owner_id)
                task.status, task.completion_evidence = 'completed', values['evidence']
                task.completed_at, task.completed_by = timezone.now(), request.user
                plan.status = 'running'
            task.save()
            if not plan.tasks.exclude(status='completed').exists(): plan.status = 'completed'
        plan.save()
        ResponseNote.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, plan=plan, author=request.user,
            text=values['note'], action=values['action'])
        self.audit('siem.response.plan_updated', plan, metadata={'action': values['action'], 'status': plan.status})
        return Response(PlanSerializer(plan).data)
