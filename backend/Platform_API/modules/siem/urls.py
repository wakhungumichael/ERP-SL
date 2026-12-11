from django.urls import path
from . import views
from .connections import (
    WazuhConnectionAPIView,
    WazuhConnectionProfileActivateAPIView,
    WazuhConnectionProfilesAPIView,
    WazuhConnectionTestAPIView,
)
from .ingestion import WazuhImportAPIView, WazuhImportCancelAPIView, WazuhAutomaticSyncAPIView
from .inventory import WazuhInventoryAPIView, EndpointGroupListAPIView
from .analysis import AnalysisEventsAPIView, ScaEventsAPIView, MitreCoverageAPIView, AnalysisEventDetailAPIView
from .vulnerabilities import WazuhVulnerabilityAPIView, VulnerabilityDetailAPIView, VulnerabilityAssigneesAPIView
from .reports import (ReportCatalogAPIView, ReportDefinitionsAPIView, ReportDefinitionDetailAPIView,
    ReportPreviewAPIView, ReportRunsAPIView, ReportRunDetailAPIView, ReportSchedulesAPIView, ReportScheduleDetailAPIView)
from .governance import ControlsAPIView, ControlDetailAPIView, ControlMembersAPIView
from .sca import ScaPoliciesAPIView, ScaPolicyChecksAPIView, ScaCollectionAPIView
from .operations import (IndicatorsAPIView, IndicatorDetailAPIView, MatchesAPIView, MatchDetailAPIView,
    CorrelateAPIView, BehaviorAPIView, BehaviorDetailAPIView, PlansAPIView, PlanDetailAPIView)
from .training import TrainingAssessmentsAPIView
from .notifications import NotificationsAPIView
from .management import ManagementProfileAPIView, ManagementOperationsAPIView, EnrollmentKeyAPIView

urlpatterns = [
    path('management/profile/', ManagementProfileAPIView.as_view()),
    path('management/operations/', ManagementOperationsAPIView.as_view()),
    path('management/operations/<uuid:pk>/key/', EnrollmentKeyAPIView.as_view()),
    path('notifications/', NotificationsAPIView.as_view()),
    path('intelligence/indicators/', IndicatorsAPIView.as_view()),
    path('intelligence/indicators/<uuid:pk>/', IndicatorDetailAPIView.as_view()),
    path('intelligence/matches/', MatchesAPIView.as_view()),
    path('intelligence/matches/<uuid:pk>/', MatchDetailAPIView.as_view()),
    path('intelligence/correlate/', CorrelateAPIView.as_view()),
    path('hunting/behavior/', BehaviorAPIView.as_view()),
    path('hunting/behavior/<uuid:pk>/', BehaviorDetailAPIView.as_view()),
    path('response/plans/', PlansAPIView.as_view()),
    path('response/plans/<uuid:pk>/', PlanDetailAPIView.as_view()),
    path('training/assessments/', TrainingAssessmentsAPIView.as_view()),
    path('sca/policies/', ScaPoliciesAPIView.as_view()),
    path('sca/policies/<uuid:pk>/checks/', ScaPolicyChecksAPIView.as_view()),
    path('connection/sca/', ScaCollectionAPIView.as_view()),
    path('reports/catalog/', ReportCatalogAPIView.as_view()),
    path('reports/definitions/', ReportDefinitionsAPIView.as_view()),
    path('reports/definitions/<uuid:pk>/', ReportDefinitionDetailAPIView.as_view()),
    path('reports/preview/', ReportPreviewAPIView.as_view()),
    path('reports/runs/', ReportRunsAPIView.as_view()),
    path('reports/runs/<uuid:pk>/', ReportRunDetailAPIView.as_view()),
    path('reports/schedules/', ReportSchedulesAPIView.as_view()),
    path('reports/schedules/<uuid:pk>/', ReportScheduleDetailAPIView.as_view()),
    path('governance/controls/', ControlsAPIView.as_view()),
    path('governance/members/', ControlMembersAPIView.as_view()),
    path('governance/controls/<uuid:pk>/', ControlDetailAPIView.as_view()),
    path('connection/vulnerabilities/', WazuhVulnerabilityAPIView.as_view()),
    path('vulnerabilities/assignees/', VulnerabilityAssigneesAPIView.as_view()),
    path('vulnerabilities/<uuid:pk>/', VulnerabilityDetailAPIView.as_view()),
    path('analysis/fim/', AnalysisEventsAPIView.as_view()),
    path('analysis/sca/', ScaEventsAPIView.as_view()),
    path('analysis/mitre/', MitreCoverageAPIView.as_view()),
    path('analysis/events/<uuid:pk>/', AnalysisEventDetailAPIView.as_view()),
    path("connection/inventory/", WazuhInventoryAPIView.as_view()),
    path("groups/", EndpointGroupListAPIView.as_view()),
    path("connection/", WazuhConnectionAPIView.as_view()),
    path("connection/profiles/", WazuhConnectionProfilesAPIView.as_view()),
    path("connection/profiles/<uuid:pk>/activate/", WazuhConnectionProfileActivateAPIView.as_view()),
    path("connection/test/", WazuhConnectionTestAPIView.as_view()),
    path("connection/import/", WazuhImportAPIView.as_view()),
    path("connection/import/cancel/", WazuhImportCancelAPIView.as_view()),
    path("connection/automatic/", WazuhAutomaticSyncAPIView.as_view()),
    path("dashboard/", views.DashboardAPIView.as_view()),
    path("events/", views.EventListAPIView.as_view()),
    path("events/export/", views.ReportAPIView.as_view()),
    path("events/<uuid:pk>/", views.EventDetailAPIView.as_view()),
    path("endpoints/", views.EndpointListAPIView.as_view()),
    path("alerts/", views.AlertListAPIView.as_view()),
    path("alerts/<uuid:pk>/", views.AlertDetailAPIView.as_view()),
    path("incidents/", views.IncidentListAPIView.as_view()),
    path("incidents/<uuid:pk>/", views.IncidentDetailAPIView.as_view()),
    path("rules/", views.RuleListAPIView.as_view()),
    path("rules/<uuid:pk>/", views.RuleDetailAPIView.as_view()),
    path("vulnerabilities/", views.FindingListAPIView.as_view()),
    path("simulation/", views.SimulationAPIView.as_view()),
    path("status/", views.StatusAPIView.as_view()),
]
