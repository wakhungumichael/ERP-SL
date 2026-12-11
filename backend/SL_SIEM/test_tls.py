"""Exercise the real Requests adapter against a local TLS server, with no Wazuh data."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import ssl
import tempfile
import threading
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import requests

from SL_SIEM.tls import VerifiedTLSAdapter, validate_tls_server_name


class TunnelTLSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Isolated legacy root')])
        server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'wazuh.indexer')])
        now = datetime.now(timezone.utc)
        # Reproduce the deployed CA's missing keyUsage, without changing TLS flags.
        cls.root = (x509.CertificateBuilder().subject_name(root_name).issuer_name(root_name)
            .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), critical=False)
            .sign(root_key, hashes.SHA256()))
        cls.server = (x509.CertificateBuilder().subject_name(server_name).issuer_name(root_name)
            .public_key(cls.server_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(cls.server_key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('wazuh.indexer')]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(root_key, hashes.SHA256()))

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.leaf_file = Path(self.directory.name) / 'server.pem'
        self.leaf_file.write_bytes(self.server.public_bytes(serialization.Encoding.PEM))
        self.root_file = Path(self.directory.name) / 'root.pem'
        self.root_file.write_bytes(self.root.public_bytes(serialization.Encoding.PEM))
        key_file = Path(self.directory.name) / 'test-only-key.pem'
        key_file.write_bytes(self.server_key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.received = []
        received = self.received
        class Handler(BaseHTTPRequestHandler):
            def do_HEAD(self):
                received.append(self.path)
                self.send_response(401)
                self.end_headers()
            def log_message(self, *args): pass
        self.server_http = HTTPServer(('127.0.0.1', 0), Handler)
        self.server_http.timeout = 3
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.leaf_file, key_file)
        self.server_http.socket = context.wrap_socket(self.server_http.socket, server_side=True)
        self.addCleanup(self.server_http.server_close)
        self.url = 'https://127.0.0.1:' + str(self.server_http.server_port) + '/'

    def request(self, trust, server_name):
        worker = threading.Thread(target=self.server_http.handle_request, daemon=True)
        worker.start()
        try:
            with requests.Session() as session:
                session.trust_env = False
                session.mount(self.url, VerifiedTLSAdapter(trust_bundle=str(trust), server_name=server_name))
                return session.head(self.url, timeout=3, verify=str(trust), allow_redirects=False)
        finally:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())

    def test_explicit_server_certificate_trust_verifies_hostname_over_loopback(self):
        response = self.request(self.leaf_file, 'wazuh.indexer')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.received, ['/'])

    def test_hostname_mismatch_rejected_before_http_request(self):
        with self.assertRaises(requests.exceptions.SSLError):
            self.request(self.leaf_file, 'wrong.example.test')
        self.assertEqual(self.received, [])

    def test_legacy_ca_failure_remains_strict_instead_of_being_bypassed(self):
        with self.assertRaises(requests.exceptions.SSLError):
            self.request(self.root_file, 'wazuh.indexer')
        self.assertEqual(self.received, [])

    def test_explicit_server_identity_supports_docker_dns_and_rejects_invalid_names(self):
        self.assertEqual(validate_tls_server_name('https://localhost:19200', 'wazuh.indexer'), 'wazuh.indexer')
        self.assertEqual(validate_tls_server_name('https://single-node-wazuh.indexer-1:9200', 'wazuh.indexer'), 'wazuh.indexer')
        for url, name in [('https://localhost:19200', '*.example.test'),
            ('https://localhost:19200', 'name:9200')]:
            with self.assertRaises(ValueError):
                validate_tls_server_name(url, name)

    def test_adapter_rejects_disabled_certificate_verification(self):
        adapter = VerifiedTLSAdapter(trust_bundle=str(self.leaf_file), server_name='wazuh.indexer')
        self.addCleanup(adapter.close)
        request = requests.Request('HEAD', self.url).prepare()
        with self.assertRaises(ValueError):
            adapter.build_connection_pool_key_attributes(request, False)
        self.assertEqual(adapter._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(adapter._context.verify_flags & ssl.VERIFY_X509_STRICT)
        self.assertTrue(adapter._context.check_hostname)
