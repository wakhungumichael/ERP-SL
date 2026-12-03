"""Provision local-only TLS material without printing or overwriting secrets."""
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
import secrets

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
private = root / '.local' / 'onlyoffice'
certs = private / 'data' / 'certs'
env_file = root / 'backend' / '.env'
managed = ('RECORDS_PUBLIC_URL', 'RECORDS_ONLYOFFICE_URL', 'RECORDS_ONLYOFFICE_JWT_SECRET', 'RECORDS_ONLYOFFICE_CA_CERT')
existing = dotenv_values(env_file) if env_file.exists() else {}
conflicts = [key for key in managed if existing.get(key)]
if conflicts or (private / 'server.env').exists():
    raise SystemExit('Existing Office settings or local credentials found. Preserve them and review before replacing.')
certs.mkdir(parents=True, exist_ok=True)
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
now = datetime.now(timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
    .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
    .not_valid_after(now + timedelta(days=365))
    .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost'), x509.DNSName('host.docker.internal'), x509.IPAddress(ip_address('127.0.0.1'))]), critical=False)
    .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
    .sign(key, hashes.SHA256()))
key_path = certs / 'onlyoffice.key'
cert_path = certs / 'onlyoffice.crt'
key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
secret = secrets.token_urlsafe(48)
(private / 'server.env').write_text('JWT_ENABLED=true\nJWT_SECRET=' + secret + '\n', encoding='utf-8')
env_file.parent.mkdir(parents=True, exist_ok=True)
with env_file.open('a', encoding='utf-8') as env:
    env.write('\n# Local-only Office development; use trusted certificates for shared deployments.\n')
    env.write('RECORDS_PUBLIC_URL=https://localhost:5173\n')
    env.write('RECORDS_ONLYOFFICE_URL=https://localhost:8443\n')
    env.write('RECORDS_ONLYOFFICE_JWT_SECRET=' + secret + '\n')
    env.write('RECORDS_ONLYOFFICE_CA_CERT=' + cert_path.as_posix() + '\n')
print('Created local TLS material and Office settings; secrets were not displayed.')
