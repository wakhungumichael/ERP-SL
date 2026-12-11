import re
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from Platform_Core.models import OrganizationMembership
from SL_SIEM.models import Endpoint, VulnerabilityFinding, VulnerabilityNote, WazuhConnection
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.vulnerabilities import sync_vulnerabilities, vulnerability_status
from .views import SiemAPIView, FindingSerializer
from .ingestion import ImportThrottle


class WazuhVulnerabilityAPIView(SiemAPIView):
    read_permission = 'view_vulnerabilityfinding'

    def get_throttles(self):
        return [ImportThrottle()] if self.request.method == 'POST' else []

    def get(self, request):
        return Response(vulnerability_status(self.tenant))

    def post(self, request):
        class Input(serializers.Serializer):
            operation = serializers.ChoiceField(choices=['configure', 'sync'])
            enabled = serializers.BooleanField(required=False)
            index_pattern = serializers.CharField(max_length=150, required=False)
            agent_id = serializers.CharField(max_length=80, required=False, allow_blank=True)
            confirm_sync = serializers.BooleanField(required=False, default=False)
        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        if data['operation'] == 'configure':
            self.require('configure_wazuh')
            if 'enabled' not in data:
                raise serializers.ValidationError({'enabled': 'Choose whether to enable vulnerability collection.'})
            pattern = data.get('index_pattern', 'wazuh-states-vulnerabilities-*')
            if not re.fullmatch(r'wazuh-states-vulnerabilities-[a-z0-9._*-]{1,120}', pattern):
                raise serializers.ValidationError({'index_pattern': 'Use a restricted wazuh-states-vulnerabilities- index pattern.'})
            connection = get_object_or_404(WazuhConnection, tenant=self.tenant, is_active=True)
            connection.vulnerabilities_enabled = data['enabled']
            connection.vulnerability_index_pattern = pattern
            connection.save(update_fields=['vulnerabilities_enabled', 'vulnerability_index_pattern', 'updated_at'])
            self.audit('siem.wazuh.vulnerability_configuration', connection, metadata={'enabled': data['enabled'], 'index_pattern': pattern})
            return Response(vulnerability_status(self.tenant))
        self.require('sync_wazuh')
        if not data['confirm_sync']:
            raise serializers.ValidationError({'confirm_sync': 'Confirm the read-only endpoint vulnerability snapshot.'})
        endpoint = get_object_or_404(Endpoint, tenant=self.tenant, provider='wazuh', is_synthetic=False,
            inventory_present=True, agent_id=data['agent_id']) if data.get('agent_id') else None
        try:
            return Response({**sync_vulnerabilities(self.tenant, endpoint=endpoint, actor=request.user), **vulnerability_status(self.tenant)})
        except ImportUnavailable as error:
            return Response({'message': str(error), **vulnerability_status(self.tenant)}, status=409)


class VulnerabilityNoteSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source='author.username', default='System', read_only=True)
    class Meta:
        model = VulnerabilityNote
        fields = ['id', 'created_at', 'author_name', 'text', 'from_status', 'to_status']


class FindingDetailSerializer(FindingSerializer):
    notes = VulnerabilityNoteSerializer(many=True, read_only=True)


class VulnerabilityDetailAPIView(SiemAPIView):
    read_permission = 'view_vulnerabilityfinding'

    def finding(self, pk, lock=False):
        qs = VulnerabilityFinding.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).select_related('endpoint', 'assigned_to')
        if lock:
            qs = qs.select_for_update()
        return get_object_or_404(qs, pk=pk)

    def get(self, request, pk):
        return Response(FindingDetailSerializer(self.finding(pk)).data)

    @transaction.atomic
    def patch(self, request, pk):
        self.require('change_vulnerabilityfinding')
        class Input(serializers.Serializer):
            note = serializers.CharField(max_length=4000)
            remediation_status = serializers.ChoiceField(choices=['new', 'triaged', 'planned', 'verifying', 'closed', 'risk_accepted'], required=False)
            assigned_to = serializers.IntegerField(required=False, allow_null=True)
            due_date = serializers.DateField(required=False, allow_null=True)
        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        finding = self.finding(pk, lock=True)
        previous = finding.remediation_status
        if data.get('remediation_status') == 'closed' and finding.status != 'resolved':
            raise serializers.ValidationError({'remediation_status': 'The source still reports this finding. Verify remediation in a complete source snapshot before closing, or document risk acceptance.'})
        assignee = data.get('assigned_to')
        if assignee is not None and not OrganizationMembership.objects.filter(tenant=self.tenant,
                user_id=assignee, is_active=True, user__is_active=True).exists():
            raise serializers.ValidationError({'assigned_to': 'Choose an active member of this organization.'})
        if 'assigned_to' in data:
            finding.assigned_to_id = assignee
        if 'due_date' in data:
            finding.due_date = data['due_date']
        finding.remediation_status = data.get('remediation_status', previous)
        finding.save(update_fields=['assigned_to', 'due_date', 'remediation_status'])
        VulnerabilityNote.objects.create(tenant=self.tenant, finding=finding, author=request.user,
            text=data['note'], from_status=previous, to_status=finding.remediation_status, is_synthetic=finding.is_synthetic)
        self.audit('siem.vulnerability.remediation', finding, metadata={'from': previous, 'to': finding.remediation_status,
            'assigned_to': finding.assigned_to_id, 'due_date': finding.due_date.isoformat() if finding.due_date else None})
        return Response(FindingDetailSerializer(finding).data)


class VulnerabilityAssigneesAPIView(SiemAPIView):
    read_permission = 'change_vulnerabilityfinding'

    def get(self, request):
        return Response({'results': list(OrganizationMembership.objects.filter(tenant=self.tenant, is_active=True,
            user__is_active=True).order_by('user__username').values('user_id', 'user__username').distinct()[:500])})
