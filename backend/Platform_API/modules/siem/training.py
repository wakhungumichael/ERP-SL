from django.db import transaction
from rest_framework import serializers
from rest_framework.response import Response
from Platform_API.modules.mixins import has_active_permission
from SL_SIEM.models import TrainingAttempt
from SL_SIEM.training import ASSESSMENTS
from .views import SiemAPIView
from .reports import ReportThrottle


class AttemptSerializer(serializers.ModelSerializer):
    participant_name = serializers.CharField(source='participant.username', default='Deleted user')
    class Meta:
        model = TrainingAttempt
        fields = ['id', 'scenario', 'version', 'earned', 'possible', 'passed', 'feedback', 'participant_name', 'created_at']


class TrainingAssessmentsAPIView(SiemAPIView):
    read_permission = 'view_trainingattempt'
    def get(self, request):
        rows = TrainingAttempt.objects.filter(tenant=self.tenant, is_synthetic=True).select_related('participant')
        if not has_active_permission(request.user, 'SL_SIEM.view_all_trainingattempt'):
            rows = rows.filter(participant=request.user)
        response = self.listing(rows, AttemptSerializer)
        response.data['assessments'] = [{'key': key, 'title': value['title'], 'version': value['version'],
            'questions': [{field: question[field] for field in ('id', 'prompt', 'options')} for question in value['questions']]}
            for key, value in ASSESSMENTS.items()]
        return response
    def get_throttles(self): return [ReportThrottle()] if self.request.method == 'POST' else []
    @transaction.atomic
    def post(self, request):
        self.require('add_trainingattempt')
        class Input(serializers.Serializer):
            scenario = serializers.ChoiceField(choices=list(ASSESSMENTS))
            version = serializers.IntegerField()
            answers = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=2))
        data = Input(data=request.data); data.is_valid(raise_exception=True)
        values = data.validated_data; assessment = ASSESSMENTS[values['scenario']]
        if values['version'] != assessment['version']:
            raise serializers.ValidationError('The assessment version changed. Reload before submitting.')
        if set(values['answers']) != {question['id'] for question in assessment['questions']}:
            raise serializers.ValidationError('Answer every assessment question.')
        feedback = [{'question': question['id'], 'correct': values['answers'][question['id']] == question['answer'],
            'explanation': question['feedback']} for question in assessment['questions']]
        earned = sum(row['correct'] for row in feedback); possible = len(feedback)
        attempt = TrainingAttempt.objects.create(tenant=self.tenant, is_synthetic=True, participant=request.user,
            scenario=values['scenario'], version=assessment['version'], answers=values['answers'], earned=earned,
            possible=possible, passed=earned/possible >= 0.75, feedback=feedback)
        self.audit('siem.training.assessment', attempt, metadata={'scenario': attempt.scenario, 'earned': earned, 'possible': possible})
        return Response(AttemptSerializer(attempt).data, status=201)
