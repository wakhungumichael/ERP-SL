from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from SL_SIEM.ingestion import ImportUnavailable, cancel_wazuh_import, import_status, sync_wazuh
from SL_SIEM.continuous import automatic_status, configure_schedule
from .views import SiemAPIView


class ImportThrottle(UserRateThrottle):
    rate = '2/min'
    scope = 'siem_wazuh_import'


class WazuhImportAPIView(SiemAPIView):
    read_permission = 'sync_wazuh'
    throttle_classes = [ImportThrottle]

    def get_throttles(self):
        return super().get_throttles() if self.request.method == 'POST' else []

    def get(self, request):
        return Response({**import_status(self.tenant), 'automatic': automatic_status(self.tenant)})

    def post(self, request):
        class Input(serializers.Serializer):
            minutes = serializers.IntegerField(min_value=1, max_value=1440, default=15)
            maximum = serializers.IntegerField(min_value=1, max_value=5000, default=1000)
            retry_attempts = serializers.IntegerField(min_value=1, max_value=5, default=2)
            confirm_import = serializers.BooleanField()
        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        if not payload.validated_data.pop('confirm_import'):
            raise serializers.ValidationError('Confirm the manual import of this organization\'s security engine alert events.')
        payload.validated_data.setdefault('retry_attempts', 2)
        try:
            return Response(sync_wazuh(self.tenant, actor=request.user, **payload.validated_data))
        except ImportUnavailable as error:
            return Response({**import_status(self.tenant), 'ok': False, 'message': str(error)}, status=409)


class WazuhImportCancelAPIView(SiemAPIView):
    read_permission = 'sync_wazuh'
    throttle_classes = [ImportThrottle]

    def post(self, request):
        result = cancel_wazuh_import(self.tenant)
        return Response(result, status=200 if result['ok'] else 409)


class WazuhAutomaticSyncAPIView(SiemAPIView):
    read_permission = 'sync_wazuh'
    throttle_classes = [ImportThrottle]

    def post(self, request):
        self.require('configure_wazuh')
        class Input(serializers.Serializer):
            enabled = serializers.BooleanField()
        payload = Input(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            return Response(configure_schedule(self.tenant, actor=request.user, **payload.validated_data))
        except ImportUnavailable as error:
            return Response({'message': str(error)}, status=409)
