"""Verify public-only imports and strict TLS checks with temporary local certificates."""
import base64
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

spec = importlib.util.spec_from_file_location('wazuh_certificates', Path(__file__).with_name('wazuh-certificates.py'))
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class PublicCertificateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'local.example.test')])
        now = datetime.now(timezone.utc)
        cls.cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(cls.key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, key_cert_sign=True,
                crl_sign=True, content_commitment=False, data_encipherment=False, key_agreement=False,
                encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(cls.key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cls.key.public_key()), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('local.example.test')]), critical=False)
            .sign(cls.key, hashes.SHA256()))
        cls.pem = cls.cert.public_bytes(serialization.Encoding.PEM).decode()

    def envelope(self, pem=None):
        payload = {'certificates': [{'role': 'manager-certificate', 'path': '/server.crt', 'pem': pem or self.pem}], 'issues': []}
        encoded = base64.b64encode(json.dumps(payload).encode()).decode()
        return 'SSH session banner\r\n' + helper.BEGIN + '\r\n' + encoded + '\r\n' + helper.END

    def test_import_requires_complete_public_certificates_and_retains_identity(self):
        parsed = helper.parse_export(self.envelope())
        info = helper.certificate_info(parsed['certificates'][0])
        self.assertEqual(info['dns_names'], ['local.example.test'])
        self.assertEqual(info['sha256'], self.cert.fingerprint(hashes.SHA256()).hex())
        with self.assertRaises(ValueError):
            helper.parse_export(self.envelope().replace(helper.END, ''))
        private = self.key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        with self.assertRaises(ValueError):
            helper.parse_export(self.envelope(self.pem + private))

    def test_remote_collector_omits_private_keys_even_in_mixed_certificate_files(self):
        private = self.key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        mapping = {
            '/var/ossec/api/configuration/ssl/server.crt': self.pem + private,
            '/etc/wazuh-indexer/certs/root-ca.pem': self.pem,
            '/etc/wazuh-indexer/opensearch.yml': 'plugins.security.ssl.http.pemcert_filepath: /etc/wazuh-indexer/certs/server-key.pem',
            '/etc/wazuh-indexer/certs/server-key.pem': private,
        }
        reads = []
        class RemotePath:
            def __init__(self, name): self.name = str(name)
            def __str__(self): return self.name
            def __truediv__(self, name): return RemotePath(self.name.rstrip('/') + '/' + str(name))
            def is_absolute(self): return self.name.startswith('/')
            def is_file(self): return self.name in mapping
            @property
            def suffix(self): return Path(self.name).suffix
            def stat(self):
                if self.name not in mapping: raise FileNotFoundError()
                return type('Stat', (), {'st_size': len(mapping[self.name])})()
            def read_text(self, **kwargs):
                reads.append(self.name)
                if self.name not in mapping: raise FileNotFoundError()
                return mapping[self.name]
        capture = io.StringIO()
        with patch('pathlib.Path', RemotePath), patch('shutil.which', return_value=None), redirect_stdout(capture):
            exec(compile(helper.REMOTE_COLLECTOR, 'remote_collector', 'exec'), {'__name__': '__main__'})
        parsed = helper.parse_export(capture.getvalue())
        self.assertEqual([record['role'] for record in parsed['certificates']], ['indexer-ca'])
        self.assertNotIn('/etc/wazuh-indexer/certs/server-key.pem', reads)
        self.assertNotIn('PRIVATE KEY', capture.getvalue())

    def test_container_discovery_reads_configured_public_paths_without_inspecting_secrets(self):
        namespace = {'__name__': 'remote_collector_test'}
        exec(compile(helper.REMOTE_COLLECTOR, 'remote_collector', 'exec'), namespace)
        manager_id, indexer_id = 'aabbccddee11', 'aabbccddee22'
        public_files = {
            (manager_id, '/var/ossec/api/configuration/api.yaml'): 'https:\n  cert: /custom/manager.crt\n  key: /custom/private.key\n',
            (manager_id, '/custom/manager.crt'): self.pem,
            (indexer_id, '/usr/share/wazuh-indexer/config/opensearch.yml'): (
                'plugins.security.ssl.http.pemcert_filepath: ${OPENSEARCH_PATH_CONF}/certs/search.pem\n'
                'plugins.security.ssl.http.pemtrustedcas_filepath: ${OPENSEARCH_PATH_CONF}/certs/root-ca.pem\n'
                'plugins.security.ssl.http.pemkey_filepath: /secret/private.key\n'),
            (indexer_id, '/usr/share/wazuh-indexer/config/certs/search.pem'): self.pem,
            (indexer_id, '/usr/share/wazuh-indexer/config/certs/root-ca.pem'): self.pem,
        }
        commands = []
        def run(command, **kwargs):
            commands.append(command)
            if command[1] == 'ps':
                self.assertEqual(command, ['docker', 'ps', '--format', '{{.ID}}\t{{.Names}}\t{{.Image}}'])
                inventory = (manager_id + '\tproject-wazuh.manager-1\twazuh/wazuh-manager:4.14.2\n'
                    + indexer_id + '\tsearch-private\tprivate-registry/custom-search:1\n')
                return subprocess.CompletedProcess(command, 0, inventory.encode())
            self.assertEqual(command[:4], ['docker', 'exec', '--user', '0'])
            self.assertEqual(command[5:7], ['head', '-c'])
            self.assertEqual(command[8], '--')
            path = command[9]
            self.assertNotIn('key', PureName(path))
            value = public_files.get((command[4], path))
            return subprocess.CompletedProcess(command, 0 if value else 1, (value or '').encode())
        class NoHostFiles:
            def __init__(self, name): pass
            def stat(self): raise FileNotFoundError()
        def PureName(path):
            return path.rsplit('/', 1)[-1]
        namespace['Path'] = NoHostFiles
        with patch('shutil.which', side_effect=lambda name: '/usr/bin/docker' if name == 'docker' else None), \
                patch('subprocess.run', side_effect=run), redirect_stdout(io.StringIO()):
            payload = namespace['collect']({'indexer_container': 'search-private'})
        self.assertEqual(len(payload['certificates']), 3)
        self.assertEqual({record['role'] for record in payload['certificates']},
            {'manager-certificate', 'indexer-certificate', 'indexer-ca'})
        self.assertIn('docker:search-private', payload['sources_checked'])
        self.assertTrue(commands)
        self.assertNotIn('private.key', json.dumps(payload))

    def test_empty_export_retains_runtime_errors_for_diagnosis(self):
        payload = {'certificates': [], 'issues': [{'role': 'manager-certificate', 'error': 'FileNotFoundError'}],
            'sources_checked': ['host'], 'runtimes': [{'runtime': 'docker', 'error': 'Cannot list running containers'}]}
        output = helper.BEGIN + '\n' + base64.b64encode(json.dumps(payload).encode()).decode() + '\n' + helper.END
        parsed = helper.parse_export(output)
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'review'
            with patch.object(helper, 'verify_tunnel') as probe:
                summary = helper.save_export(parsed, destination, 'reader@example.test', {'manager': 15500, 'indexer': 19200})
            probe.assert_not_called()
            self.assertEqual(json.loads((destination / 'summary.json').read_text())['runtimes'], payload['runtimes'])
            self.assertFalse((destination / 'public-certificates.pem').exists())
            self.assertFalse(summary['tls']['manager']['ok'])

    def test_progress_shows_password_prompt_and_hides_split_export_markers(self):
        stream = io.BytesIO()
        display = helper.ProgressDisplay(stream)
        prompt = b'[sudo] password for siem: '
        display.feed(prompt)
        self.assertEqual(stream.getvalue(), prompt)
        display.feed(helper.BEGIN[:10].encode())
        display.feed((helper.BEGIN[10:] + '\nENCODED_PUBLIC_CERTIFICATES\n' + helper.END[:5]).encode())
        display.feed((helper.END[5:] + '\nConnection closed.').encode())
        display.finish()
        self.assertEqual(stream.getvalue(), prompt + b'\nConnection closed.')

    def run_tls_check(self, server_name):
        with tempfile.TemporaryDirectory() as directory:
            cert_path = Path(directory) / 'cert.pem'
            key_path = Path(directory) / 'key.pem'
            cert_path.write_text(self.pem)
            key_path.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.maximum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert_path, key_path)
            received = []
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                listener.listen(1)
                listener.settimeout(10)
                def serve():
                    try:
                        connection, _ = listener.accept()
                        with connection:
                            with context.wrap_socket(connection, server_side=True) as tls:
                                tls.settimeout(5)
                                received.append(tls.recv(1))
                    except (OSError, ssl.SSLError):
                        pass
                worker = threading.Thread(target=serve, daemon=True)
                worker.start()
                result = helper.verify_tunnel(cert_path, listener.getsockname()[1],
                    {'dns_names': [server_name], 'ip_addresses': []})
                worker.join(timeout=10)
                self.assertFalse(worker.is_alive())
                return result, received

    def test_tls_verifies_trusted_identity_without_sending_application_data(self):
        result, received = self.run_tls_check('local.example.test')
        self.assertTrue(result['ok'], result)
        self.assertEqual(received, [b''])

    def test_tls_rejects_hostname_mismatch_and_missing_san(self):
        result, _ = self.run_tls_check('wrong.example.test')
        self.assertFalse(result['ok'])
        result = helper.verify_tunnel('unused.pem', 15500, {'dns_names': [], 'ip_addresses': []})
        self.assertFalse(result['ok'])
        self.assertIn('Reissue', result['message'])


if __name__ == '__main__':
    unittest.main()
