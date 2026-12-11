"""Exercise every private API action before its business handler can run."""
from django.test import SimpleTestCase
from django.urls import URLResolver, get_resolver
from rest_framework.test import APIRequestFactory

# Public entry points have separate credentials, signatures, or deliberately
# published content. Any new anonymously reachable action needs explicit review.
PUBLIC_ACTIONS = {
    'PublicPrintedDocumentAPIView': {'GET'},
    'AuthStatusAPIView': {'GET'},
    'PublicSiteConfigurationAPIView': {'GET'},
    'PublicAppIconAPIView': {'GET'},
    'PublicWebManifestAPIView': {'GET'},
    'PublicRegistrationAPIView': {'POST'},
    'TokenLoginAPIView': {'POST'},
    'ForgotPasswordAPIView': {'POST'},
    'IndustryListCreateAPIView': {'GET'},
    'PublicInvoicePayView': {'GET'},
    'PublicTicketFormAPIView': {'GET', 'POST'},
    'TicketingInboundEmailAPIView': {'POST'},
    'TicketingInboundWhatsAppAPIView': {'GET', 'POST'},
    'PublicTicketCreateListExportAPIView': {'GET', 'POST'},
    'PublicTicketTrackAPIView': {'GET'},
    'PublicTicketExportAPIView': {'GET'},
    'PublicTicketStatusAPIView': {'GET'},
    'PublicTicketTimelineAPIView': {'GET'},
    'PublicTicketReplyAPIView': {'POST'},
    'PublicTicketCloseAPIView': {'PATCH'},
    'OnlyOfficeSourceAPIView': {'GET'},
    'OnlyOfficeViewSourceAPIView': {'GET'},
    'OnlyOfficeCallbackAPIView': {'POST'},
    'MicrosoftCallbackAPIView': {'POST'},
    'StationAgentAPIView': {'POST'},
}

# These signing entry points deliberately accept anonymous requests. Registration
# is feature gated; activation and verification validate their supplied tokens.
# Match exact routes so a similarly named private handler is never exempted.
PUBLIC_SIGNING_ACTIONS = {
    ('api/signing/v1/public/register/', 'POST'),
    ('api/signing/v1/public/activate/', 'POST'),
    ('api/signing/v1/public/verify/', 'POST'),
}


def api_patterns(patterns=None, prefix=''):
    for entry in patterns or get_resolver().url_patterns:
        route = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from api_patterns(entry.url_patterns, route)
        elif route.startswith('api/'):
            yield route, entry.callback


class AuthenticationBoundaryTests(SimpleTestCase):
    def test_all_private_api_actions_reject_anonymous_requests(self):
        factory = APIRequestFactory()
        checked = 0
        for route, callback in api_patterns():
            cls = getattr(callback, 'cls', None)
            if cls is None:
                self.assertEqual(route, 'api/healthz')
                continue
            actions = getattr(callback, 'actions', {})
            for method in ('get', 'post', 'put', 'patch', 'delete'):
                if (actions and method not in actions) or (not actions and not hasattr(cls, method)):
                    continue
                if method.upper() in PUBLIC_ACTIONS.get(cls.__name__, set()):
                    continue
                if (route, method.upper()) in PUBLIC_SIGNING_ACTIONS:
                    continue
                with self.subTest(route=route, method=method):
                    # Authentication and permissions must reject the request
                    # before entering a handler or looking up a private object.
                    response = callback(factory.generic(method.upper(), '/' + route))
                    self.assertIn(response.status_code, (401, 403))
                    checked += 1
        self.assertGreater(checked, 700)

    def test_scanner_agent_requires_its_own_credential(self):
        from Platform_API.modules.records.connector_views import StationAgentAPIView
        response = StationAgentAPIView.as_view()(APIRequestFactory().post('/api/records/scanner-agent/', {}, format='json'))
        self.assertEqual(response.status_code, 401)
