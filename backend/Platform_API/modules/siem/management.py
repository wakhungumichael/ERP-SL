from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from Platform_Core.credentials import encrypt_credential
from Platform_API.modules.mixins import has_active_permission
from SL_SIEM.models import WazuhConnection, WazuhManagementProfile, WazuhManagementOperation
from SL_SIEM.endpoint_management import (ACTION_PERMISSIONS, credential_context, fingerprint, run_action, collect_key)
from .views import SiemAPIView


def connection_for(tenant):
    return get_object_or_404(WazuhConnection, tenant=tenant, is_active=True)


def serialize_profile(connection, profile):
    return {'configured': bool(profile and profile.password_encrypted), 'enabled': bool(profile and profile.enabled),
        'connection_id': str(connection.pk), 'connection_name': connection.name,
        'route_current': bool(profile and profile.route_sha256 == fingerprint(connection)),
        'username': profile.username if profile else '', 'enrollment_enabled': bool(profile and profile.enrollment_enabled),
        'group_prefix': profile.group_prefix if profile else 'erp-', 'agent_prefix': profile.agent_prefix if profile else 'erp-'}


class ManagementProfileAPIView(SiemAPIView):
    read_permission = 'configure_wazuh_management'

    def get(self, request):
        if self.synthetic:
            raise serializers.ValidationError('security engine management is available only in the security engine source.')
        connection = connection_for(self.tenant)
        return Response(serialize_profile(connection, WazuhManagementProfile.objects.filter(connection=connection).first()))

    @transaction.atomic
    def put(self, request):
        if self.synthetic:
            raise serializers.ValidationError('Choose security engine data to configure management.')
        class Input(serializers.Serializer):
            username = serializers.RegexField(r'^[A-Za-z0-9_][A-Za-z0-9_.-]{0,149}$', max_length=150)
            password = serializers.CharField(max_length=4096, required=False, allow_blank=True, trim_whitespace=False, write_only=True)
            enabled = serializers.BooleanField(default=False)
            enrollment_enabled = serializers.BooleanField(default=False)
            group_prefix = serializers.RegexField(r'^[A-Za-z0-9][A-Za-z0-9_.-]{1,58}-$', max_length=60)
            agent_prefix = serializers.RegexField(r'^[A-Za-z0-9][A-Za-z0-9_.-]{1,58}-$', max_length=60)
            confirm_dedicated = serializers.BooleanField(default=False)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        values = data.validated_data
        type(self.tenant).objects.select_for_update().get(pk=self.tenant.pk)
        connection = connection_for(self.tenant)
        if values['username'] == connection.manager_user or values['username'].lower() in ('wazuh', 'wazuh-wui', 'admin', 'root'):
            raise serializers.ValidationError('Use a dedicated restricted management service account, separate from the reader and administrator accounts.')
        if values['enabled'] and (not values['confirm_dedicated'] or not connection.enabled or not connection.dedicated):
            raise serializers.ValidationError('Confirm this is a dedicated organization source and enable its existing read connection first.')
        if WazuhManagementOperation.objects.filter(connection=connection, status='running', lease_until__gt=timezone.now()).exists():
            raise serializers.ValidationError('Wait for the current management action to finish before changing its profile.')
        profile, _ = WazuhManagementProfile.objects.select_for_update().get_or_create(connection=connection)
        password = values.pop('password', '')
        if not password and profile.username and profile.username != values['username']:
            raise serializers.ValidationError('Enter a password for the new management username.')
        if password:
            profile.password_encrypted = encrypt_credential(password, context=credential_context(connection))
        if values['enabled'] and not profile.password_encrypted:
            raise serializers.ValidationError('Enter the restricted management account password before enabling actions.')
        values.pop('confirm_dedicated')
        for key, value in values.items():
            setattr(profile, key, value)
        profile.route_sha256 = fingerprint(connection)
        profile.save()
        self.audit('siem.wazuh.management_configured', connection, metadata={'enabled': profile.enabled,
            'enrollment_enabled': profile.enrollment_enabled, 'group_prefix': profile.group_prefix, 'agent_prefix': profile.agent_prefix})
        return Response(serialize_profile(connection, profile))


class ManagementThrottle(UserRateThrottle):
    scope = 'siem_wazuh_management'
    rate = '6/min'


class OperationSerializer(serializers.ModelSerializer):
    key_available = serializers.SerializerMethodField()
    class Meta:
        model = WazuhManagementOperation
        fields = ['id', 'action', 'target', 'status', 'message', 'agent_id', 'created_at', 'finished_at', 'key_available', 'key_expires_at']
    def get_key_available(self, obj):
        return bool(obj.key_encrypted and not obj.key_collected_at and obj.key_expires_at and obj.key_expires_at > timezone.now())


class ManagementOperationsAPIView(SiemAPIView):
    read_permission = 'view_endpoint'
    throttle_classes = [ManagementThrottle]

    def get_throttles(self):
        return super().get_throttles() if self.request.method == 'POST' else []

    def get(self, request):
        if self.synthetic:
            return Response({'count': 0, 'results': [], 'capabilities': {}, 'configured': False})
        connection = connection_for(self.tenant)
        profile = WazuhManagementProfile.objects.filter(connection=connection).first()
        capabilities = {action: has_active_permission(request.user, 'SL_SIEM.' + permission)
            for action, permission in ACTION_PERMISSIONS.items()}
        allowed = [action for action, permitted in capabilities.items() if permitted]
        # Enrollment metadata is private to its requesting officer.
        qs = WazuhManagementOperation.objects.filter(connection=connection, actor=request.user, action__in=allowed)
        qs.filter(key_expires_at__lte=timezone.now()).exclude(key_encrypted='').update(key_encrypted='')
        qs.filter(status='running', lease_until__lte=timezone.now()).update(status='unknown', finished_at=timezone.now(),
            message='The process stopped before confirming the result. Check the security engine before creating another request.')
        response = self.listing(qs, OperationSerializer)
        response.data.update(capabilities=capabilities, configured=bool(profile and profile.enabled
            and profile.route_sha256 == fingerprint(connection)),
            enrollment_enabled=bool(profile and profile.enrollment_enabled),
            group_prefix=profile.group_prefix if profile else '', agent_prefix=profile.agent_prefix if profile else '')
        return response

    def post(self, request):
        if self.synthetic:
            raise serializers.ValidationError('Live security engine management cannot run against simulation data.')
        class Input(serializers.Serializer):
            request_id = serializers.UUIDField()
            action = serializers.ChoiceField(choices=list(ACTION_PERMISSIONS))
            confirm = serializers.BooleanField()
            note = serializers.CharField(max_length=1000)
            group = serializers.RegexField(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$', required=False)
            endpoint_id = serializers.UUIDField(required=False)
            name = serializers.RegexField(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$', required=False)
            ip = serializers.CharField(max_length=45, default='any')
            def validate_ip(self, value):
                if value == 'any':
                    return value
                return serializers.IPAddressField().run_validation(value)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        values = data.validated_data
        self.require(ACTION_PERMISSIONS[values['action']])
        if not values['confirm']:
            raise serializers.ValidationError('Confirm the displayed live security engine management action.')
        keys = {'create_group': ('group',), 'assign_group': ('group', 'endpoint_id'), 'enroll_agent': ('name', 'ip')}[values['action']]
        if any(key not in values for key in keys):
            raise serializers.ValidationError('Supply all fields required for this action.')
        target = {key: str(values[key]) for key in keys}
        # Include the human reason in the idempotency identity and audit metadata;
        # enrollment secrets are never part of input, target or history.
        target['note'] = values['note']
        operation = run_action(self.tenant, request.user, request_id=values['request_id'], action=values['action'], target=target)
        return Response(OperationSerializer(operation).data, status=200 if operation.status == 'applied' else 409)


class EnrollmentKeyAPIView(SiemAPIView):
    read_permission = 'enroll_wazuh_agent'
    throttle_classes = [ManagementThrottle]

    def post(self, request, pk):
        if self.synthetic:
            raise serializers.ValidationError('Enrollment keys are available only for live security engine registration.')
        class Input(serializers.Serializer):
            confirm_collect = serializers.BooleanField()
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        if not data.validated_data['confirm_collect']:
            raise serializers.ValidationError('Confirm the one-time enrollment key collection.')
        result = collect_key(self.tenant, request.user, pk)
        response = Response(result if result else {'message': 'This enrollment key expired. Retrieve it through your security engine administrator.'},
            status=200 if result else 410)
        response['Cache-Control'] = 'private, no-store'
        response['Pragma'] = 'no-cache'
        return response
