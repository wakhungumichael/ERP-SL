import csv
import io
from django.db.models import Count, Max
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from SL_SIEM.models import EventAnalysis, EventTactic, EventTechnique
from SL_SIEM.reporting import security_pdf
from .views import SiemAPIView, EventSerializer, SiemPagination


class AnalysisEventSerializer(EventSerializer):
    fim_path = serializers.CharField(source='analysis.fim_path', read_only=True)
    fim_change = serializers.CharField(source='analysis.fim_change', read_only=True)
    sca_policy = serializers.CharField(source='analysis.sca_policy', read_only=True)
    sca_check = serializers.CharField(source='analysis.sca_check', read_only=True)
    sca_title = serializers.CharField(source='analysis.sca_title', read_only=True)
    sca_result = serializers.CharField(source='analysis.sca_result', read_only=True)


class AnalysisExportMixin:
    def export(self, *, title, columns, rows, total, distribution):
        format = self.request.query_params.get('download')
        if format not in ('csv', 'pdf'):
            raise serializers.ValidationError({'download': 'Choose csv or pdf.'})
        prepared_by = self.request.user.get_full_name() or self.request.user.username
        if format == 'pdf':
            data = security_pdf(tenant=self.tenant, title=title, columns=columns, rows=rows,
                total_count=total, filters='; '.join(f'{key}: {value}' for key, value in self.request.query_params.items()
                    if key in ('source', 'hours', 'start', 'end', 'search', 'severity', 'agent_id', 'technique', 'tactic', 'policy', 'sca_result', 'fim_change') and value),
                prepared_by=prepared_by, distribution=distribution, synthetic=self.synthetic)
            response = HttpResponse(data, content_type='application/pdf')
        else:
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(['organization', *columns, 'synthetic'])
            def safe(value):
                value = str(value) if value is not None else ''
                return "'"+value if value.lstrip().startswith(('=', '+', '-', '@')) else value
            for row in rows:
                writer.writerow([safe(self.tenant.name), *[safe(value) for value in row], str(self.synthetic).upper()])
            response = HttpResponse(buffer.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="sl-siem-{self.kind}-{"simulation" if self.synthetic else "security"}.{format}"'
        self.audit('siem.report.exported', metadata={'dataset': self.kind, 'format': format, 'rows': len(rows), 'synthetic': self.synthetic})
        return response


class AnalysisEventsAPIView(AnalysisExportMixin, SiemAPIView):
    kind = 'fim'

    def get(self, request):
        base = self.events()
        qs = base.filter(**{f'analysis__is_{self.kind}': True}).select_related('endpoint', 'analysis')
        distribution_field = 'analysis__fim_change' if self.kind == 'fim' else 'analysis__sca_result'
        distribution = {row[distribution_field] or 'unknown': row['count'] for row in qs.order_by().values(distribution_field).annotate(count=Count('id', distinct=True))}
        if request.query_params.get('download'):
            columns = ['Observed', 'Endpoint', 'Severity', 'File path', 'Change'] if self.kind == 'fim' else ['Observed', 'Endpoint', 'Severity', 'Policy', 'Check', 'Result']
            fields = ['timestamp', 'endpoint__hostname', 'severity'] + (['analysis__fim_path', 'analysis__fim_change'] if self.kind == 'fim' else ['analysis__sca_policy', 'analysis__sca_title', 'analysis__sca_result'])
            cap = 200 if request.query_params['download'] == 'pdf' else 10000
            rows = [[value.isoformat() if hasattr(value, 'isoformat') else value for value in row] for row in qs.values_list(*fields)[:cap]]
            return self.export(title='File integrity changes' if self.kind == 'fim' else 'SCA assessment alert history',
                columns=columns, rows=rows, total=qs.count(), distribution=distribution)
        paginator = SiemPagination()
        page = paginator.paginate_queryset(qs, request)
        response = paginator.get_paginated_response(AnalysisEventSerializer(page, many=True).data)
        response.data['summary'] = {'events': qs.count(), 'endpoints': qs.order_by().values('endpoint_id').distinct().count(), 'distribution': distribution}
        response.data['analysis_pending'] = base.filter(analysis__isnull=True).count()
        return response


class ScaEventsAPIView(AnalysisEventsAPIView):
    kind = 'sca'


class AnalysisEventDetailAPIView(SiemAPIView):
    def get(self, request, pk):
        event = get_object_or_404(self.events().select_related('endpoint', 'analysis'), pk=pk)
        data = AnalysisEventSerializer(event).data
        analysis = EventAnalysis.objects.filter(event=event).first()
        data['analysis'] = analysis.details if analysis else {}
        data['techniques'] = list(event.analysis_techniques.values('code', 'name').order_by('code'))
        data['tactics'] = list(event.analysis_tactics.order_by('name').values_list('name', flat=True))
        return Response(data)


class MitreCoverageAPIView(AnalysisExportMixin, SiemAPIView):
    kind = 'mitre'

    def get(self, request):
        events = self.events().order_by()
        if request.query_params.get('events') == '1':
            return self.listing(events.filter(analysis_techniques__isnull=False).distinct().select_related('endpoint', 'analysis').order_by('-timestamp', 'id'), AnalysisEventSerializer)
        rows = EventTechnique.objects.filter(event__in=events).values('code').annotate(
            name=Max('name'), event_count=Count('event_id', distinct=True),
            endpoint_count=Count('event__endpoint_id', distinct=True), last_seen=Max('event__timestamp')).order_by('-event_count', 'code')
        tactics = list(EventTactic.objects.filter(event__in=events).values('name').annotate(count=Count('event_id', distinct=True)).order_by('-count', 'name'))
        if request.query_params.get('download'):
            cap = 200 if request.query_params['download'] == 'pdf' else 10000
            return self.export(title='Observed MITRE ATT&CK techniques', columns=['Technique', 'Name', 'Events', 'Endpoints', 'Last observed'],
                rows=[[row['code'], row['name'], row['event_count'], row['endpoint_count'], row['last_seen'].isoformat()] for row in rows[:cap]],
                total=rows.count(), distribution={row['name']: row['count'] for row in tactics[:10]})
        paginator = SiemPagination()
        page = paginator.paginate_queryset(rows, request)
        response = paginator.get_paginated_response([{**row, 'id': row['code']} for row in page])
        response.data['tactics'] = tactics
        response.data['summary'] = {'mapped_events': events.filter(analysis_techniques__isnull=False).distinct().count(),
            'unmapped_events': events.filter(analysis_techniques__isnull=True).distinct().count(), 'techniques': rows.count()}
        response.data['analysis_pending'] = events.filter(analysis__isnull=True).count()
        return response
