from django.db import transaction
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from Platform_Core.audit import log_business_event
from SL_Records.access import require
from SL_Records.models import OfficeEditingPolicy
from SL_Records.office_policy import auto_tracking
from .views import RecordsAPIView


class OfficeEditingSettingsAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, 'manage_record_configuration')
        response = Response({'auto_track_changes': auto_tracking(self.tenant), 'formats': ['docx'],
            'providers': ['onlyoffice', 'microsoft365']})
        response['Cache-Control'] = 'private, no-store'
        return response

    @transaction.atomic
    def post(self, request):
        require(request.user, 'manage_record_configuration')
        value = request.data.get('auto_track_changes')
        if not isinstance(value, bool):
            raise ValidationError({'auto_track_changes': 'Choose enabled or disabled.'})
        policy, _ = OfficeEditingPolicy.objects.select_for_update().get_or_create(tenant=self.tenant)
        before = policy.auto_track_changes
        if before != value:
            policy.auto_track_changes = value
            policy.save(update_fields=['auto_track_changes', 'updated_at'])
            log_business_event(event_group='system', event_type='records_office_editing_policy', tenant=self.tenant,
                actor=request.user, metadata={'before': {'auto_track_changes': before}, 'after': {'auto_track_changes': value}})
        return self.get(request)
