from django.db.models import Q, Count, Max
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from SL_SIEM.models import ScaPolicy, ScaCheck, ScaSyncState, Endpoint, WazuhConnection
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.sca import sync_sca
from .views import SiemAPIView
from .ingestion import ImportThrottle


class PolicySerializer(serializers.ModelSerializer):
    hostname = serializers.CharField(source='endpoint.hostname')
    agent_id = serializers.CharField(source='endpoint.agent_id')
    class Meta:
        model = ScaPolicy
        fields = ['id', 'hostname', 'agent_id', 'policy_id', 'name', 'description', 'passed', 'failed', 'invalid',
            'total_checks', 'score', 'start_scan', 'end_scan', 'synced_at', 'references', 'hash_file']


class CheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScaCheck
        fields = ['id', 'check_id', 'title', 'result', 'description', 'rationale', 'remediation', 'reason', 'references', 'compliance']


class ScaPoliciesAPIView(SiemAPIView):
    read_permission = 'view_scapolicy'

    def policies(self):
        qs = ScaPolicy.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('endpoint')
        if not self.synthetic:
            connection = WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).first()
            if not connection:
                return qs.none()
            qs = qs.filter(source_namespace=connection.source_namespace)
        agent = self.request.query_params.get('agent_id', '').strip()[:80]
        search = self.request.query_params.get('search', '').strip()[:200]
        if agent:
            qs = qs.filter(endpoint__agent_id=agent)
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(policy_id__icontains=search) | Q(endpoint__hostname__icontains=search))
        return qs

    def get(self, request):
        response = self.listing(self.policies(), PolicySerializer)
        connection = WazuhConnection.objects.filter(tenant=self.tenant, is_active=True).first()
        states = ScaSyncState.objects.filter(endpoint__tenant=self.tenant, endpoint__inventory_present=True,
            source_namespace=connection.source_namespace) if connection and not self.synthetic else ScaSyncState.objects.none()
        response.data['collection'] = {'enabled': bool(connection and connection.sca_enabled),
            'endpoints_collected': states.filter(synced_at__isnull=False).count(),
            'latest_snapshot': states.aggregate(value=Max('synced_at'))['value'],
            'failed_endpoints': states.filter(status='failed').count(),
            'explanation': 'Complete per-endpoint policy/check state from a completed Manager scan. Scores are source policy assessments; they do not certify organization-wide compliance.'}
        return response


class ScaPolicyChecksAPIView(ScaPoliciesAPIView):
    def get(self, request, pk):
        policy = get_object_or_404(self.policies(), pk=pk)
        qs = policy.checks.all()
        result = request.query_params.get('result', '')
        if result:
            if result not in ('passed', 'failed', 'not_applicable'):
                raise serializers.ValidationError('Choose passed, failed or not applicable checks.')
            qs = qs.filter(result=result)
        search = request.query_params.get('check_search', '').strip()[:200]
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(check_id__icontains=search) | Q(remediation__icontains=search))
        response = self.listing(qs, CheckSerializer)
        response.data['policy'] = PolicySerializer(policy).data
        return response


class ScaCollectionAPIView(SiemAPIView):
    read_permission = 'view_scapolicy'

    def get_throttles(self):
        return [ImportThrottle()]

    def post(self, request):
        if self.synthetic:
            raise serializers.ValidationError('Select imported security engine data for source collection.')
        class Input(serializers.Serializer):
            operation = serializers.ChoiceField(choices=['configure', 'sync'])
            enabled = serializers.BooleanField(required=False)
            agent_id = serializers.CharField(max_length=80, required=False)
            confirm_sync = serializers.BooleanField(default=False)
        data = Input(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if values['operation'] == 'configure':
            self.require('configure_wazuh')
            if 'enabled' not in values:
                raise serializers.ValidationError('Choose whether to enable SCA snapshot collection.')
            connection = get_object_or_404(WazuhConnection, tenant=self.tenant, is_active=True)
            connection.sca_enabled = values['enabled']
            connection.save(update_fields=['sca_enabled', 'updated_at'])
            self.audit('siem.wazuh.sca_configuration', connection, metadata={'enabled': connection.sca_enabled})
            return Response({'enabled': connection.sca_enabled})
        self.require('sync_wazuh')
        if not values['confirm_sync']:
            raise serializers.ValidationError('Confirm the bounded read-only source snapshot.')
        endpoint = get_object_or_404(Endpoint, tenant=self.tenant, agent_id=values['agent_id'], provider='wazuh',
            is_synthetic=False, inventory_present=True) if values.get('agent_id') else None
        try:
            return Response(sync_sca(self.tenant, endpoint=endpoint, actor=request.user))
        except ImportUnavailable as error:
            return Response({'message': str(error)}, status=409)
