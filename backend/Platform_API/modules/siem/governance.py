from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from Platform_Core.models import OrganizationMembership
from SL_SIEM.models import SecurityControl, SecurityControlNote
from .views import SiemAPIView


class ControlNoteSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.username', default='Deleted user')
    class Meta:
        model = SecurityControlNote
        fields = ['id', 'author_name', 'created_at', 'text', 'from_status', 'to_status']


class ControlSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source='owner.username', default='Unassigned')
    notes = ControlNoteSerializer(many=True, read_only=True)
    class Meta:
        model = SecurityControl
        fields = ['id', 'code', 'title', 'framework', 'status', 'owner', 'owner_name', 'review_due', 'evidence', 'updated_at', 'notes']


class ControlInput(serializers.Serializer):
    code = serializers.CharField(max_length=60)
    title = serializers.CharField(max_length=200)
    framework = serializers.CharField(max_length=100, default='Organization security baseline')
    status = serializers.ChoiceField(choices=['not_assessed', 'in_progress', 'effective', 'gap', 'not_applicable'], default='not_assessed')
    owner = serializers.IntegerField(allow_null=True, default=None)
    review_due = serializers.DateField(allow_null=True, default=None)
    evidence = serializers.CharField(max_length=8000, allow_blank=True, default='')
    note = serializers.CharField(max_length=4000)


class ControlsAPIView(SiemAPIView):
    read_permission = 'view_securitycontrol'

    def get(self, request):
        qs = SecurityControl.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('owner').prefetch_related('notes__author')
        search = request.query_params.get('search', '').strip()[:200]
        if search:
            from django.db.models import Q
            qs = qs.filter(Q(code__icontains=search) | Q(title__icontains=search) | Q(framework__icontains=search))
        return self.listing(qs, ControlSerializer)

    @transaction.atomic
    def post(self, request):
        self.require('add_securitycontrol')
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        data = ControlInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        self.validate_control(values)
        note = values.pop('note')
        if SecurityControl.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic, code=values['code']).exists():
            raise serializers.ValidationError('This control code already exists in the selected source.')
        owner = values.pop('owner')
        control = SecurityControl.objects.create(tenant=self.tenant, is_synthetic=self.synthetic, owner_id=owner, **values)
        SecurityControlNote.objects.create(tenant=self.tenant, control=control, is_synthetic=self.synthetic,
            author=request.user, text=note, to_status=control.status)
        self.audit('siem.control.created', control, metadata={'status': control.status})
        return Response(ControlSerializer(control).data, status=201)

    def validate_control(self, data):
        if data.get('owner') is not None and not OrganizationMembership.objects.filter(tenant=self.tenant,
                user_id=data['owner'], is_active=True, user__is_active=True).exists():
            raise serializers.ValidationError({'owner': 'Choose an active member of this organization.'})
        if data.get('status') == 'effective' and (not data.get('evidence', '').strip() or data.get('owner') is None):
            raise serializers.ValidationError('An effective control requires a named owner and documented review evidence.')


class ControlDetailAPIView(ControlsAPIView):
    def get(self, request, pk):
        return Response(ControlSerializer(get_object_or_404(SecurityControl.objects.select_related('owner'),
            pk=pk, tenant=self.tenant, is_synthetic=self.synthetic)).data)

    @transaction.atomic
    def patch(self, request, pk):
        self.require('change_securitycontrol')
        control = get_object_or_404(SecurityControl.objects.select_for_update(), pk=pk,
            tenant=self.tenant, is_synthetic=self.synthetic)
        # Full reviewed state is submitted with a note; identifiers remain immutable.
        input_data = {key: getattr(control, key) for key in ('code', 'title', 'framework', 'status', 'review_due', 'evidence')}
        input_data['owner'] = control.owner_id
        input_data.update({key: value for key, value in request.data.items() if key != 'code'})
        data = ControlInput(data=input_data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        self.validate_control(values)
        note, previous = values.pop('note'), control.status
        owner = values.pop('owner')
        for key, value in values.items():
            setattr(control, key, value)
        control.owner_id = owner
        control.save()
        SecurityControlNote.objects.create(tenant=self.tenant, control=control, is_synthetic=self.synthetic,
            author=request.user, text=note, from_status=previous, to_status=control.status)
        self.audit('siem.control.reviewed', control, metadata={'from': previous, 'to': control.status})
        return Response(ControlSerializer(control).data)


class ControlMembersAPIView(SiemAPIView):
    read_permission = 'view_securitycontrol'

    def get(self, request):
        if not (self.membership.is_org_admin or request.user.is_superuser):
            from Platform_API.modules.mixins import has_active_permission
            if not any(has_active_permission(request.user, 'SL_SIEM.'+permission) for permission in ('add_securitycontrol', 'change_securitycontrol')):
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied('Your role cannot assign control ownership.')
        return Response({'results': list(OrganizationMembership.objects.filter(tenant=self.tenant,
            is_active=True, user__is_active=True).order_by('user__username').values('user_id', 'user__username')[:500])})
