import csv
import io
from django.db.models import Count, Q
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from SL_SIEM.inventory import inventory_status, sync_inventory
from SL_SIEM.ingestion import ImportUnavailable
from SL_SIEM.models import EndpointGroup
from SL_SIEM.reporting import security_pdf
from .views import SiemAPIView, Filters


class InventoryThrottle(UserRateThrottle):
    rate = '2/min'
    scope = 'siem_wazuh_inventory'


class WazuhInventoryAPIView(SiemAPIView):
    read_permission = 'view_endpoint'
    throttle_classes = [InventoryThrottle]

    def get_throttles(self):
        return super().get_throttles() if self.request.method == 'POST' else []

    def get(self, request):
        return Response(inventory_status(self.tenant))

    def post(self, request):
        self.require('sync_wazuh')
        class Input(serializers.Serializer):
            confirm_sync = serializers.BooleanField()
        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        if not payload.validated_data['confirm_sync']:
            raise serializers.ValidationError('Confirm the inventory synchronization.')
        try:
            return Response(sync_inventory(self.tenant, actor=request.user))
        except ImportUnavailable as error:
            return Response({'ok': False, 'message': str(error)}, status=409)


class GroupSerializer(serializers.ModelSerializer):
    endpoint_count = serializers.IntegerField()
    active_count = serializers.IntegerField()
    disconnected_count = serializers.IntegerField()

    class Meta:
        model = EndpointGroup
        fields = ['id', 'name', 'endpoint_count', 'active_count', 'disconnected_count']


class EndpointGroupListAPIView(SiemAPIView):
    read_permission = 'view_endpoint'

    def get(self, request):
        filters = Filters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        membership = Q(endpoints__tenant=self.tenant, endpoints__inventory_present=True,
            endpoints__is_synthetic=self.synthetic)
        groups = EndpointGroup.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic).annotate(
            endpoint_count=Count('endpoints', filter=membership),
            active_count=Count('endpoints', filter=membership & Q(endpoints__status='active')),
            disconnected_count=Count('endpoints', filter=membership & Q(endpoints__status='disconnected')),
        ).filter(Q(endpoint_count__gt=0) | Q(manager_confirmed_at__isnull=False)).order_by('name', 'id')
        if filters.validated_data['search']:
            groups = groups.filter(name__icontains=filters.validated_data['search'])
        download = request.query_params.get('download')
        if not download:
            return self.listing(groups, GroupSerializer)
        if download not in ('csv', 'pdf'):
            raise serializers.ValidationError('Choose csv or pdf.')
        columns = ['Group', 'Endpoints', 'Active', 'Disconnected']
        rows = list(groups.values_list('name', 'endpoint_count', 'active_count', 'disconnected_count')[:200 if download == 'pdf' else 10000])
        source = 'simulation' if self.synthetic else 'wazuh'
        if download == 'pdf':
            content = security_pdf(tenant=self.tenant, title='Endpoint groups report', columns=columns,
                rows=rows, total_count=groups.count(), filters='Source: ' + source,
                prepared_by=request.user.get_full_name() or request.user.username,
                distribution={}, synthetic=self.synthetic)
            response = HttpResponse(content, content_type='application/pdf')
        else:
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([("'" + str(value)) if str(value).lstrip().startswith(('=', '+', '-', '@')) else value for value in row])
            response = HttpResponse(buffer.getvalue(), content_type='text/csv')
        self.audit('siem.report.exported', metadata={'dataset': 'groups', 'rows': len(rows), 'format': download})
        response['Content-Disposition'] = f'attachment; filename="sl-siem-{"simulation" if self.synthetic else "security"}-groups.{download}"'
        return response
