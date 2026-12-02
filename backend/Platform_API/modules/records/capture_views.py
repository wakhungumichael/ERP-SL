from rest_framework.response import Response
from SL_Records.access import require
from SL_Records.capture import capture_health
from .views import RecordsAPIView


class CaptureHealthAPIView(RecordsAPIView):
    def get(self, request):
        require(request.user, "manage_record_configuration")
        return Response(capture_health(self.tenant))
