from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from SL_SIEM.models import SecurityNotificationPreference, SecurityAlert
from .views import SiemAPIView, AlertSerializer


class NotificationsAPIView(SiemAPIView):
    read_permission = 'view_securityalert'

    def get(self, request):
        preference = SecurityNotificationPreference.objects.filter(tenant=self.tenant, user=request.user, is_synthetic=self.synthetic).first()
        severity = preference.minimum_severity if preference else 'high'
        enabled = preference.enabled if preference else True
        levels = ['critical', 'high', 'medium', 'low', 'informational']
        alerts = SecurityAlert.objects.filter(tenant=self.tenant, is_synthetic=self.synthetic,
            severity__in=levels[:levels.index(severity)+1]).exclude(status='dismissed')
        if preference and preference.last_reviewed_at:
            alerts = alerts.filter(created_at__gt=preference.last_reviewed_at)
        if not enabled:
            alerts = alerts.none()
        response = self.listing(alerts.select_related('endpoint', 'rule'), AlertSerializer)
        response.data['preferences'] = {'enabled': enabled, 'minimum_severity': severity,
            'last_reviewed_at': preference.last_reviewed_at if preference else None,
            'delivery': 'In-app only. Email, SMS and external messaging are not configured.'}
        return response

    def patch(self, request):
        self.require('change_securitynotificationpreference')
        class Input(serializers.Serializer):
            enabled = serializers.BooleanField(required=False)
            minimum_severity = serializers.ChoiceField(choices=['critical', 'high', 'medium', 'low', 'informational'], required=False)
            mark_reviewed = serializers.BooleanField(default=False)
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        if values.pop('mark_reviewed'):
            values['last_reviewed_at'] = timezone.now()
        preference, _ = SecurityNotificationPreference.objects.update_or_create(tenant=self.tenant, user=request.user, is_synthetic=self.synthetic, defaults=values)
        self.audit('siem.notifications.preference', preference, metadata={'enabled': preference.enabled, 'minimum_severity': preference.minimum_severity})
        return self.get(request)
