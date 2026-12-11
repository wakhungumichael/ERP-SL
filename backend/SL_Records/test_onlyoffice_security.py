import jwt
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from SL_Records.onlyoffice_security import verified_callback, trusted_download_path


class OnlyOfficeSecurityTests(SimpleTestCase):
    secret = 'unit-test-secret-' * 3

    def token(self, payload, **claims):
        return 'Bearer ' + jwt.encode({'payload': payload, **claims}, self.secret, algorithm='HS256')

    def test_callback_uses_signed_payload_and_session_key(self):
        signed = self.token({'key': 'session-1', 'status': 2, 'url': 'https://office.test/file'}, operation='callback')
        self.assertEqual(verified_callback(signed, self.secret, 'session-1')['status'], 2)
        for header, key in [(signed, 'other'), ('Bearer broken', 'session-1'), ('', 'session-1'),
                            (self.token({'key': 'session-1', 'status': 2}, operation='download'), 'session-1'),
                            (self.token({'key': 'session-1', 'status': True}), 'session-1')]:
            with self.assertRaises(ValidationError):
                verified_callback(header, self.secret, key)
        with self.assertRaises(ValidationError):
            verified_callback(signed, 'wrong-secret-' * 4, 'session-1')

    def test_download_is_limited_to_configured_https_origin(self):
        origin = 'https://office.test:8443'
        self.assertEqual(trusted_download_path('https://office.test:8443/cache/file?token=x', origin), '/cache/file?token=x')
        for value in ['http://office.test:8443/file', 'https://evil.test/file', 'https://office.test/file',
                      'https://office.test:8443@evil.test/file', 'https://office.test:8443/file#fragment',
                      'https://office.test:8443\\@evil.test/file']:
            with self.assertRaises(ValidationError):
                trusted_download_path(value, origin)

    def test_download_is_limited_to_the_configured_proxy_path(self):
        origin = 'https://erp.example.test/onlyoffice'
        self.assertEqual(trusted_download_path('https://erp.example.test/onlyoffice/cache/file?token=x', origin),
                         '/onlyoffice/cache/file?token=x')
        for value in ('https://erp.example.test/api/records/', 'https://erp.example.test/onlyoffice-other/file',
                      'https://erp.example.test/onlyoffice/%2e%2e/api/records/',
                      'https://erp.example.test/onlyoffice/cache%2ffile',
                      'https://other.test/onlyoffice/cache/file'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                trusted_download_path(value, origin)
        with self.assertRaises(ValidationError):
            trusted_download_path('https://erp.example.test/onlyoffice/cache/file', 'https://erp.example.test/../onlyoffice')
