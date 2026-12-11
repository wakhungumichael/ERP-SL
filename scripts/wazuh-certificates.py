"""Collect public Wazuh certificates over verified SSH; never copy private keys."""
import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes


BEGIN = "SL_SIEM_PUBLIC_CERTIFICATES_BEGIN"
END = "SL_SIEM_PUBLIC_CERTIFICATES_END"

# Runs on the Linux Wazuh host. Only certificate settings and certificate files
# are returned. No service changes, secret exports, or remote files are written.
REMOTE_COLLECTOR = Path(__file__).with_name('wazuh_public_certificates_remote.py').read_text(encoding='utf-8')


def parse_export(output):
    if output.count(BEGIN) != 1 or output.count(END) != 1:
        raise ValueError('No complete certificate export received. Check SSH/sudo authentication.')
    encoded = ''.join(output.split(BEGIN, 1)[1].split(END, 1)[0].split())
    if len(encoded) > 600000:
        raise ValueError('Certificate export exceeds limit.')
    payload = json.loads(base64.b64decode(encoded, validate=True))
    records = payload['certificates']
    if not isinstance(records, list) or len(records) > 32:
        raise ValueError('Invalid certificate export size.')
    for record in records:
        if record['role'] not in {'manager-certificate', 'manager-ca', 'indexer-certificate', 'indexer-ca'}:
            raise ValueError('Unknown certificate role.')
        pem = record['pem']
        if not isinstance(pem, str) or len(pem) > 65536:
            raise ValueError('Invalid certificate size.')
        blocks = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', pem, re.S)
        remainder = pem
        for block in blocks:
            x509.load_pem_x509_certificate(block.encode('ascii'))
            remainder = remainder.replace(block, '')
        if not blocks or remainder.strip():
            raise ValueError('The export must contain public certificates only, without private keys.')
    return payload


def certificate_info(record):
    cert = x509.load_pem_x509_certificate(record['pem'].encode('ascii'))
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        dns = san.get_values_for_type(x509.DNSName)
        ips = [str(value) for value in san.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        dns, ips = [], []
    return {'role': record['role'], 'source': record.get('source', 'host'), 'source_path': record['path'],
        'subject': cert.subject.rfc4514_string(), 'issuer': cert.issuer.rfc4514_string(),
        'dns_names': dns, 'ip_addresses': ips,
        'sha256': cert.fingerprint(hashes.SHA256()).hex(),
        'valid_until': cert.not_valid_after_utc.isoformat()}


def verify_tunnel(bundle, port, info, trusted_server_certificate=None):
    # Only connect through local loopback, verifying chain AND the certificate
    # identity through SNI. No HTTP request, password or API token is sent.
    names = [name for name in info['dns_names'] if '*' not in name] + info['ip_addresses']
    if not names:
        return {'ok': False, 'message': 'No usable subject alternative name. Reissue this API certificate with an approved DNS/IP SAN.'}
    context = (ssl.create_default_context(cadata=trusted_server_certificate) if trusted_server_certificate
        else ssl.create_default_context(cafile=str(bundle)))
    context.verify_flags |= ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN
    context.hostname_checks_common_name = False
    failures = []
    for name in names[:16]:
        try:
            try:
                ipaddress.ip_address(name)
            except ValueError:
                if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{0,252}', name):
                    continue
            with socket.create_connection(('127.0.0.1', port), timeout=5) as connection:
                with context.wrap_socket(connection, server_hostname=name) as tls:
                    if trusted_server_certificate:
                        peer = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True))
                        if peer.fingerprint(hashes.SHA256()).hex() != info['sha256']:
                            raise ssl.SSLError('Peer certificate differs from the SSH-exported certificate.')
                    return {'ok': True, 'tls_server_name': name, 'local_port': port,
                        'trust_mode': 'ssh-exported-server-certificate' if trusted_server_certificate else 'ca-chain',
                        'message': ('SSH-exported server certificate and hostname verified. ' if trusted_server_certificate else
                            'Certificate chain and server identity verified. ') + 'API authentication has not been tested.'}
        except ssl.SSLCertVerificationError as error:
            failures.append({'error': type(error).__name__, 'verify_code': error.verify_code,
                'reason': error.verify_message})
        except (OSError, ssl.SSLError) as error:
            failures.append({'error': type(error).__name__})
    return {'ok': False, 'message': 'TLS verification failed through the local tunnel.', 'errors': failures}


def save_export(payload, destination, ssh_host, ports):
    """Keep useful discovery diagnostics even when no certificates were found."""
    destination.mkdir(parents=True, exist_ok=False)
    summary = {'ssh_host': ssh_host, 'certificates': [], 'issues': payload.get('issues', []),
        'runtimes': payload.get('runtimes', []), 'sources_checked': payload.get('sources_checked', []),
        'tls': {engine: {'ok': False, 'message': 'API certificate not found; TLS identity was not checked.'}
            for engine in ('manager', 'indexer')}, 'tls_candidates': []}
    records = payload['certificates']
    bundle = destination / 'public-certificates.pem'
    if records:
        bundle.write_text('\n'.join(record['pem'] for record in records), encoding='ascii')
    trusted_servers = []
    for record in records:
        info = certificate_info(record)
        summary['certificates'].append(info)
        if info['role'].endswith('-certificate'):
            engine = info['role'].split('-')[0]
            # The exact public leaf came through an authenticated SSH channel.
            # Trust it directly without relaxing strict TLS certificate checks.
            leaf = re.search(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', record['pem'], re.S).group()
            result = verify_tunnel(bundle, ports[engine], info, trusted_server_certificate=leaf)
            summary['tls_candidates'].append({'engine': engine, 'source': info['source'], **result})
            if not summary['tls'][engine]['ok']:
                summary['tls'][engine] = {'source': info['source'], **result}
            candidate = {'engine': engine, 'pem': leaf,
                'tls_server_name': result.get('tls_server_name') or next(
                    (name for name in info['dns_names'] if '*' not in name),
                    next(iter(info['ip_addresses']), '')), 'verified': result['ok']}
            previous = next((item for item in trusted_servers if item['engine'] == engine), None)
            if previous is None:
                trusted_servers.append(candidate)
            elif result['ok'] and not previous['verified']:
                trusted_servers[trusted_servers.index(previous)] = candidate
    if trusted_servers:
        (destination / 'trusted-server-certificates.pem').write_text(
            '\n'.join(item['pem'] for item in trusted_servers) + '\n', encoding='ascii')
    proposal = {'enabled': False, 'dedicated': False, 'index_pattern': 'wazuh-alerts-4.x-*',
        'ca_certificate_file': str(destination / 'trusted-server-certificates.pem'),
        'manager_user': '', 'indexer_user': ''}
    for engine in ('manager', 'indexer'):
        proposal[engine + '_url'] = 'https://localhost:' + str(ports[engine])
        proposal[engine + '_tls_server_name'] = next(
            (item['tls_server_name'] for item in trusted_servers if item['engine'] == engine), '')
    (destination / 'connection-settings.json').write_text(json.dumps(proposal, indent=2), encoding='utf-8')
    (destination / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return summary


def review_export(directory, ports):
    """Recheck an existing SSH export without another server login."""
    previous = json.loads((directory / 'summary.json').read_text(encoding='utf-8'))
    pem = (directory / 'public-certificates.pem').read_text(encoding='ascii')
    blocks = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', pem, re.S)
    by_fingerprint = {x509.load_pem_x509_certificate(block.encode()).fingerprint(hashes.SHA256()).hex(): block
        for block in blocks}
    records = []
    for info in previous['certificates']:
        records.append({'role': info['role'], 'source': info.get('source', 'host'), 'path': info['source_path'],
            'pem': by_fingerprint[info['sha256']] + '\n'})
    payload = {'certificates': records, 'issues': previous.get('issues', []),
        'runtimes': previous.get('runtimes', []), 'sources_checked': previous.get('sources_checked', [])}
    # Apply the same public-only parser to a saved export before using it.
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    parse_export(BEGIN + '\n' + encoded + '\n' + END)
    destination = directory / ('review-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    return destination, save_export(payload, destination, previous['ssh_host'], ports)


class ProgressDisplay:
    """Show interactive prompts immediately while hiding the encoded export."""
    def __init__(self, stream):
        self.stream = stream
        self.pending = b''
        self.hidden = False

    def feed(self, chunk):
        self.pending += chunk
        while self.pending:
            marker = (END if self.hidden else BEGIN).encode()
            position = self.pending.find(marker)
            if position >= 0:
                if not self.hidden:
                    self.stream.write(self.pending[:position])
                self.pending = self.pending[position + len(marker):]
                self.hidden = not self.hidden
                continue
            # Retain only a possible split marker; never delay an ordinary prompt.
            keep = next((length for length in range(min(len(marker) - 1, len(self.pending)), 0, -1)
                if self.pending.endswith(marker[:length])), 0)
            visible = self.pending[:-keep] if keep else self.pending
            if not self.hidden:
                self.stream.write(visible)
            self.pending = self.pending[-keep:] if keep else b''
            break
        self.stream.flush()

    def finish(self):
        if not self.hidden:
            self.stream.write(self.pending)
            self.stream.flush()
        self.pending = b''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--ssh', help='SSH_USER@SSH_HOST')
    mode.add_argument('--review', type=Path, help='Recheck certificates in an existing SSH export directory, without SSH login')
    parser.add_argument('--port', type=int, default=22)
    parser.add_argument('--identity-file', type=Path)
    parser.add_argument('--no-sudo', action='store_true')
    parser.add_argument('--manager-port', type=int, default=15500)
    parser.add_argument('--indexer-port', type=int, default=19200)
    parser.add_argument('--manager-container', help='Override automatic Manager container discovery (name or ID)')
    parser.add_argument('--indexer-container', help='Override automatic Indexer container discovery (name or ID)')
    for engine in ('manager', 'indexer'):
        parser.add_argument('--' + engine + '-cert', help='Override the public API certificate path on the server/container')
        parser.add_argument('--' + engine + '-ca', help='Override the public CA path on the server/container')
    args = parser.parse_args()
    if args.review:
        if not all(1 <= port <= 65535 for port in (args.manager_port, args.indexer_port)):
            parser.error('Ports must be between 1 and 65535.')
        destination, summary = review_export(args.review.resolve(strict=True),
            {'manager': args.manager_port, 'indexer': args.indexer_port})
        print('Review saved: ' + str(destination / 'summary.json'))
        print('Trusted server certificates: ' + str(destination / 'trusted-server-certificates.pem'))
        print('Connection settings draft: ' + str(destination / 'connection-settings.json'))
        for engine, result in summary['tls'].items():
            print(engine.title() + ': ' + result['message'])
        return 0 if all(result['ok'] for result in summary['tls'].values()) else 2
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*', args.ssh):
        parser.error('Use SSH_USER@SSH_HOST without shell characters.')
    if not all(1 <= port <= 65535 for port in (args.port, args.manager_port, args.indexer_port)):
        parser.error('Ports must be between 1 and 65535.')
    options = {key: value for key, value in vars(args).items()
        if key.endswith(('_container', '_cert', '_ca')) and value}
    for key, value in options.items():
        if key.endswith('_container'):
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value):
                parser.error('Container overrides must be a container name or ID.')
        elif not value.startswith('/') or '\x00' in value:
            parser.error('Certificate overrides must use absolute Linux paths.')
    ssh = shutil.which('ssh')
    if not ssh:
        parser.error('OpenSSH client is required.')
    encoded_options = base64.b64encode(json.dumps(options).encode()).decode()
    collector = "import base64,json\nOPTIONS = json.loads(base64.b64decode('" + encoded_options + "'))\n" + REMOTE_COLLECTOR
    encoded = base64.b64encode(collector.encode()).decode()
    remote = 'python3 -c "import base64;exec(base64.b64decode(\'' + encoded + '\'))"'
    if not args.no_sudo:
        remote = "sudo -p '[sudo] password for %u: ' " + remote
    command = [ssh, '-tt', '-o', 'StrictHostKeyChecking=yes', '-o', 'ForwardAgent=no',
        '-o', 'ConnectTimeout=10', '-p', str(args.port)]
    if args.identity_file:
        command += ['-i', str(args.identity_file.resolve(strict=True))]
    command += [args.ssh, remote]
    print('Keep the tunnel running in the first terminal. This command opens a separate read-only SSH session.', flush=True)
    print('Enter SSH/sudo passwords only at terminal prompts; typed passwords stay hidden.', flush=True)
    print('The helper checks the host and running Wazuh Docker/Podman containers without changing services.', flush=True)
    process = subprocess.Popen(command, stdout=subprocess.PIPE)
    captured = bytearray()
    display = ProgressDisplay(sys.stdout.buffer)
    try:
        while True:
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                break
            captured.extend(chunk)
            if len(captured) > 700000:
                process.terminate()
                raise ValueError('SSH output exceeds the certificate collection limit.')
            display.feed(chunk)
        if process.wait() != 0:
            raise ValueError('SSH certificate collection failed. Check the terminal error above.')
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait()
        process.stdout.close()
        display.finish()
    payload = parse_export(captured.decode('utf-8', errors='replace'))
    destination = Path(__file__).resolve().parents[1] / '.local' / 'wazuh' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    summary = save_export(payload, destination, args.ssh, {'manager': args.manager_port, 'indexer': args.indexer_port})
    if payload['certificates']:
        print('\nPublic certificates saved: ' + str(destination / 'public-certificates.pem'))
    else:
        print('\nNo public certificates found. Discovery diagnostics were saved for review.')
    print('Review summary: ' + str(destination / 'summary.json'))
    for engine, result in summary['tls'].items():
        print(engine.title() + ': ' + result['message'])
    print('No ERP settings, OS trust store, hosts file or Wazuh services were changed.')
    return 0 if payload['certificates'] else 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError) as error:
        print('Certificate setup: ' + str(error), file=sys.stderr)
        sys.exit(1)
