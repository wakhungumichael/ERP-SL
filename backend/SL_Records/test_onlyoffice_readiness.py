from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from SL_Records import tests as fixtures


@override_settings(RECORDS_ONLYOFFICE_URL='https://office.example.test',
    RECORDS_ONLYOFFICE_JWT_SECRET='test-secret-' * 4, RECORDS_PUBLIC_URL='https://erp.example.test',
    RECORDS_ONLYOFFICE_ERP_ORIGIN='https://erp.example.test', RECORDS_ONLYOFFICE_EDITING_ENABLED=False, RECORDS_ONLYOFFICE_CA_CERT='')
class OnlyOfficeReadinessTests(TestCase):
    setUp = fixtures.RecordsTests.setUp

    def test_readiness_never_returns_secret_or_enables_editing_implicitly(self):
        response = self.client.get('/api/records/onlyoffice/readiness/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['prerequisites'], {'document_server': True, 'jwt_secret': True, 'erp_https': True, 'callback_https': True})
        self.assertFalse(response.data['editing_available'])
        self.assertNotIn('test-secret', str(response.data))
        self.assertEqual(response['Cache-Control'], 'private, no-store')

    @override_settings(RECORDS_ONLYOFFICE_EDITING_ENABLED=True)
    def test_readiness_and_availability_agree_on_enabled_and_missing_callback(self):
        for endpoint in ('readiness', 'availability'):
            self.assertTrue(self.client.get(f'/api/records/onlyoffice/{endpoint}/').data['editing_available'])
            with override_settings(RECORDS_ONLYOFFICE_ERP_ORIGIN='http://erp.example.test'):
                self.assertFalse(self.client.get(f'/api/records/onlyoffice/{endpoint}/').data['editing_available'])

    @patch('Platform_API.modules.records.onlyoffice_views.http.client.HTTPSConnection')
    def test_health_checks_fixed_operator_origin_and_response(self, connection):
        response = MagicMock(status=200)
        response.read.return_value = b'true'
        connection.return_value.getresponse.return_value = response
        result = self.client.post('/api/records/onlyoffice/health/', {'url': 'https://attacker.invalid'}, format='json')
        self.assertTrue(result.data['reachable'])
        self.assertFalse(result.data['editing_available'])
        connection.assert_called_once_with('office.example.test', port=443, timeout=5)
        connection.return_value.request.assert_called_once_with('GET', '/healthcheck', headers={'Accept': 'text/plain'})
        response.status = 302
        self.assertFalse(self.client.post('/api/records/onlyoffice/health/').data['reachable'])
        connection.return_value.getresponse.side_effect = OSError('private details')
        failed = self.client.post('/api/records/onlyoffice/health/')
        self.assertFalse(failed.data['reachable'])
        self.assertNotIn('private details', str(failed.data))

    def test_rejects_insecure_or_invalid_configuration_and_unprivileged_access(self):
        with override_settings(RECORDS_ONLYOFFICE_URL='http://office.example.test'):
            self.assertFalse(self.client.get('/api/records/onlyoffice/readiness/').data['prerequisites']['document_server'])
            self.assertEqual(self.client.post('/api/records/onlyoffice/health/').status_code, 400)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get('/api/records/onlyoffice/readiness/').status_code, 403)
        self.assertEqual(self.client.post('/api/records/onlyoffice/health/').status_code, 403)

    @override_settings(RECORDS_ONLYOFFICE_URL='https://erp.example.test/onlyoffice', RECORDS_ONLYOFFICE_EDITING_ENABLED=True)
    @patch('Platform_API.modules.records.onlyoffice_views.http.client.HTTPSConnection')
    def test_proxy_path_is_used_for_health_checks(self, connection):
        response = MagicMock(status=200)
        response.read.return_value = b'true'
        connection.return_value.getresponse.return_value = response
        self.assertTrue(self.client.get('/api/records/onlyoffice/readiness/').data['editing_available'])
        self.assertTrue(self.client.post('/api/records/onlyoffice/health/').data['reachable'])
        connection.return_value.request.assert_called_once_with('GET', '/onlyoffice/healthcheck', headers={'Accept': 'text/plain'})
