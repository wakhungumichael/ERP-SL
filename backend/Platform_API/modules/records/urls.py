from django.urls import path
from . import exchange_v1
from . import views as v
from .capture_views import CaptureHealthAPIView, CaptureQueueHealthAPIView, CaptureQueueAPIView
from .file_plan_views import FilePlanAPIView
from .workspace_views import WorkspaceAPIView
from .onlyoffice_views import OnlyOfficeReadinessAPIView, OnlyOfficeHealthAPIView
from .onlyoffice_edit_views import OnlyOfficeAvailabilityAPIView, OnlyOfficeSessionAPIView, OnlyOfficeSourceAPIView, OnlyOfficeCallbackAPIView
from .onlyoffice_edit_views import OnlyOfficeViewConfigAPIView, OnlyOfficeViewSourceAPIView
from .preview_views import VersionPreviewAPIView
from .office_policy_views import OfficeEditingSettingsAPIView
from .microsoft_views import (MicrosoftSettingsAPIView, MicrosoftConnectAPIView, MicrosoftCallbackAPIView, MicrosoftOfficeHealthAPIView,
    OutlookAPIView, OfficeSessionsAPIView, OfficeSessionActionAPIView)
from .connector_views import (StationsAPIView, ScanJobsAPIView, StationAgentAPIView, IntegrationClientsAPIView,
    ExchangeDocumentsAPIView, ExchangeDocumentAPIView, ExchangeDownloadAPIView, ExchangeArchiveAPIView)
from .experience_views import ChoicesAPIView, VersionComparisonAPIView, AccessExplanationAPIView, PreservationPackageAPIView, DispositionReportAPIView

urlpatterns = [
    path("exchange/v1/capabilities/", exchange_v1.CapabilitiesAPIView.as_view()),
    path("exchange/v1/documents/", exchange_v1.DocumentsAPIView.as_view()),
    path("exchange/v1/documents/<uuid:uid>/", exchange_v1.DocumentAPIView.as_view()),
    path("exchange/v1/documents/<uuid:uid>/versions/<int:number>/download/", exchange_v1.DownloadAPIView.as_view()),
    path("exchange/v1/documents/<uuid:uid>/archive/", exchange_v1.ArchiveAPIView.as_view()),
    path("exchange/v1/documents/<uuid:uid>/references/", exchange_v1.ReferencesAPIView.as_view()),
    path("workspace/", WorkspaceAPIView.as_view()),
    path("file-plan/", FilePlanAPIView.as_view()),
    path("microsoft/settings/", MicrosoftSettingsAPIView.as_view()),
    path("office/settings/", OfficeEditingSettingsAPIView.as_view()),
    path("onlyoffice/readiness/", OnlyOfficeReadinessAPIView.as_view()),
    path("onlyoffice/health/", OnlyOfficeHealthAPIView.as_view()),
    path("onlyoffice/availability/", OnlyOfficeAvailabilityAPIView.as_view()),
    path("documents/<int:pk>/versions/<int:number>/office-preview/", OnlyOfficeViewConfigAPIView.as_view()),
    path("onlyoffice-views/<str:ticket>/source/", OnlyOfficeViewSourceAPIView.as_view()),
    path("documents/<int:pk>/onlyoffice/", OnlyOfficeSessionAPIView.as_view()),
    path("onlyoffice-sessions/<uuid:key>/source/", OnlyOfficeSourceAPIView.as_view()),
    path("onlyoffice-sessions/<uuid:key>/callback/", OnlyOfficeCallbackAPIView.as_view()),
    path("microsoft/connect/", MicrosoftConnectAPIView.as_view()),
    path("microsoft/office-health/", MicrosoftOfficeHealthAPIView.as_view()),
    path("microsoft/callback/", MicrosoftCallbackAPIView.as_view()),
    path("microsoft/messages/", OutlookAPIView.as_view()),
    path("documents/<int:pk>/office/", OfficeSessionsAPIView.as_view()),
    path("office-sessions/<int:pk>/<slug:action>/", OfficeSessionActionAPIView.as_view()),
    path("scanner-stations/", StationsAPIView.as_view()),
    path("scanner-stations/<int:pk>/", StationsAPIView.as_view()),
    path("scan-jobs/", ScanJobsAPIView.as_view()),
    path("scan-jobs/<int:pk>/", ScanJobsAPIView.as_view()),
    path("scanner-agent/", StationAgentAPIView.as_view()),
    path("integration-clients/", IntegrationClientsAPIView.as_view()),
    path("integration-clients/<int:pk>/", IntegrationClientsAPIView.as_view()),
    path("exchange/documents/", ExchangeDocumentsAPIView.as_view()),
    path("exchange/documents/<int:pk>/", ExchangeDocumentAPIView.as_view()),
    path("exchange/documents/<int:pk>/versions/<int:number>/download/", ExchangeDownloadAPIView.as_view()),
    path("exchange/documents/<int:pk>/archive/", ExchangeArchiveAPIView.as_view()),
    path("documents/<int:pk>/versions/<int:number>/preview/", VersionPreviewAPIView.as_view()),
    path("capture-health/", CaptureHealthAPIView.as_view()),
    path("capture-queue-health/", CaptureQueueHealthAPIView.as_view()),
    path("capture-queue/", CaptureQueueAPIView.as_view()),
    path("choices/<slug:kind>/", ChoicesAPIView.as_view()),
    path("reports/registry/", v.RegistryReportAPIView.as_view()),
    path("governance/history/", v.GovernanceHistoryAPIView.as_view()),
    path("configuration/", v.ConfigurationAPIView.as_view()),
    path("configuration/<slug:kind>/", v.ConfigurationAPIView.as_view()),
    path("configuration/<slug:kind>/<int:pk>/", v.ConfigurationAPIView.as_view()),
    path("templates/<int:pk>/", v.TemplateAPIView.as_view()),
    path("saved-searches/", v.SavedSearchAPIView.as_view()),
    path("saved-searches/<int:pk>/", v.SavedSearchAPIView.as_view()),
    path("documents/", v.DocumentsAPIView.as_view()),
    path("documents/browse/", v.DocumentBrowseAPIView.as_view()),
    path("documents/<int:pk>/", v.DocumentAPIView.as_view()),
    path("documents/<int:pk>/history/<slug:kind>/", v.DocumentHistoryBrowseAPIView.as_view()),
    path("documents/<int:pk>/history/versions/<int:number>/", v.DocumentVersionMetadataAPIView.as_view()),
    path("documents/<int:pk>/access-explanation/", AccessExplanationAPIView.as_view()),
    path("documents/<int:pk>/preservation-package/", PreservationPackageAPIView.as_view()),
    path("documents/<int:pk>/disposition-report/", DispositionReportAPIView.as_view()),
    path("documents/<int:pk>/compare/", VersionComparisonAPIView.as_view()),
    path("documents/<int:pk>/versions/", v.VersionsAPIView.as_view()),
    path("documents/<int:pk>/text-editor/", v.TextEditorAPIView.as_view()),
    path("documents/<int:pk>/versions/<int:number>/download/", v.DownloadAPIView.as_view()),
    path("documents/<int:pk>/actions/<slug:action>/", v.DocumentActionAPIView.as_view()),
    path("documents/<int:pk>/registry/", v.RegistryAPIView.as_view()),
    path("documents/<int:pk>/links/", v.LinksAPIView.as_view()),
    path("documents/<int:pk>/links/<int:link_id>/", v.LinksAPIView.as_view()),
]
