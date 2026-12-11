"""Read-only public-certificate discovery, executed over verified SSH on Linux."""
import base64
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import ssl
import subprocess


def read_file(source, name, limit=65536):
    if source.get('runtime'):
        result = subprocess.run([source['runtime'], 'exec', '--user', '0', source['id'],
            'head', '-c', str(limit + 1), '--', name], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=10)
        if result.returncode:
            raise OSError('Container file could not be read')
        data = result.stdout
        if len(data) > limit:
            raise ValueError('File exceeds limit')
        return data.decode('ascii')
    path = Path(name)
    if path.stat().st_size > limit:
        raise ValueError('File exceeds limit')
    return path.read_text(encoding='ascii')


def settings(source, name):
    try:
        return read_file(source, name, 131072).splitlines()
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        return []


def scalar(value):
    return value.split(' #', 1)[0].strip().strip("\"'")


def resolve_name(name, directory):
    name = name.replace('${OPENSEARCH_PATH_CONF}', directory)
    if '$' in name:
        raise ValueError('Unresolved certificate path variable')
    return str(PurePosixPath(name) if name.startswith('/') else PurePosixPath(directory) / name)


def discover_sources(options):
    sources = [{'label': 'host', 'engines': ['manager', 'indexer']}]
    runtimes = []
    for runtime in ('docker', 'podman'):
        if not shutil.which(runtime):
            continue
        try:
            result = subprocess.run([runtime, 'ps', '--format', '{{.ID}}\t{{.Names}}\t{{.Image}}'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True)
            inventory = []
            for line in result.stdout.decode('utf-8', errors='replace').splitlines()[:50]:
                fields = line.split('\t')
                if len(fields) != 3 or not re.fullmatch(r'[a-f0-9]{8,64}', fields[0]):
                    continue
                container_id, name, image = fields
                inventory.append({'id': container_id, 'name': name, 'image': image})
                engines = []
                for engine in ('manager', 'indexer'):
                    selected = options.get(engine + '_container')
                    matches = (selected in (container_id, name)) if selected else (
                        'wazuh' in (name + ' ' + image).lower() and engine in (name + ' ' + image).lower())
                    if matches:
                        engines.append(engine)
                if engines and len(sources) < 9:
                    sources.append({'label': runtime + ':' + name, 'runtime': runtime,
                        'id': container_id, 'engines': engines})
            runtimes.append({'runtime': runtime, 'containers': inventory})
        except (OSError, subprocess.SubprocessError):
            runtimes.append({'runtime': runtime, 'error': 'Cannot list running containers; check runtime permissions.'})
    return sources, runtimes


def certificate_paths(source, options, issues):
    paths = {}
    if 'manager' in source['engines']:
        paths.update({'manager-certificate': '/var/ossec/api/configuration/ssl/server.crt',
            'manager-ca': '/var/ossec/api/configuration/ssl/ca.crt'})
        in_https = False
        for line in settings(source, '/var/ossec/api/configuration/api.yaml'):
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            if not line[0].isspace():
                in_https = line.strip() == 'https:'
                continue
            if in_https and ':' in line:
                key, value = line.strip().split(':', 1)
                if key in ('cert', 'ca') and scalar(value):
                    role = 'manager-certificate' if key == 'cert' else 'manager-ca'
                    try:
                        paths[role] = resolve_name(scalar(value), '/var/ossec/api/configuration/ssl')
                    except ValueError:
                        issues.append({'source': source['label'], 'role': role, 'error': 'UnresolvedPathVariable'})
    if 'indexer' in source['engines']:
        paths['indexer-ca'] = '/etc/wazuh-indexer/certs/root-ca.pem'
        directory = '/etc/wazuh-indexer'
        for config_path in ('/etc/wazuh-indexer/opensearch.yml',
            '/usr/share/wazuh-indexer/config/opensearch.yml', '/usr/share/wazuh-indexer/opensearch.yml'):
            lines = settings(source, config_path)
            if not lines:
                continue
            directory = str(PurePosixPath(config_path).parent)
            for line in lines:
                if line.lstrip().startswith('#') or ':' not in line:
                    continue
                key, value = line.split(':', 1)
                role = {'plugins.security.ssl.http.pemcert_filepath': 'indexer-certificate',
                    'plugins.security.ssl.http.pemtrustedcas_filepath': 'indexer-ca'}.get(key.strip())
                if role and scalar(value):
                    try:
                        paths[role] = resolve_name(scalar(value), directory)
                    except ValueError:
                        issues.append({'source': source['label'], 'role': role, 'error': 'UnresolvedPathVariable'})
            break
        if 'indexer-certificate' not in paths and not options.get('indexer_cert'):
            for name in ('indexer.pem', 'wazuh-indexer.pem', 'wazuh.indexer.pem'):
                candidate = str(PurePosixPath(directory) / 'certs' / name)
                try:
                    read_file(source, candidate)
                    paths['indexer-certificate'] = candidate
                    break
                except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
                    pass
    for engine in source['engines']:
        for suffix, role_suffix in (('cert', 'certificate'), ('ca', 'ca')):
            if options.get(engine + '_' + suffix):
                paths[engine + '-' + role_suffix] = options[engine + '_' + suffix]
    return paths


def collect(options=None):
    options = options or {}
    sources, runtimes = discover_sources(options)
    issues, records, total_size = [], [], 0
    for source in sources:
        print('Checking public certificates: ' + source['label'], flush=True)
        for role, name in certificate_paths(source, options, issues).items():
            path = PurePosixPath(name)
            try:
                if path.suffix.lower() not in ('.crt', '.pem', '.cer') or re.search(r'(^|[-_.])keys?($|[-_.])', path.name, re.I):
                    raise ValueError('Not a certificate filename')
                text = read_file(source, name)
                blocks = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', text, re.S)
                remainder = text
                for block in blocks:
                    ssl.PEM_cert_to_DER_cert(block)
                    remainder = remainder.replace(block, '')
                if not blocks or remainder.strip():
                    raise ValueError('Expected public certificates only')
                pem = '\n'.join(blocks) + '\n'
                if total_size + len(pem) > 262144 or len(records) >= 32:
                    raise ValueError('Certificate export exceeds limit')
                total_size += len(pem)
                records.append({'role': role, 'source': source['label'], 'path': name, 'pem': pem})
            except (OSError, ValueError, UnicodeError, subprocess.SubprocessError) as error:
                issues.append({'source': source['label'], 'role': role, 'path': name, 'error': type(error).__name__})
    return {'certificates': records, 'issues': issues, 'runtimes': runtimes,
        'sources_checked': [source['label'] for source in sources]}


if __name__ == '__main__':
    result = collect(globals().get('OPTIONS', {}))
    print('SL_SIEM_PUBLIC_CERTIFICATES_BEGIN', flush=True)
    print(base64.b64encode(json.dumps(result).encode()).decode(), flush=True)
    print('SL_SIEM_PUBLIC_CERTIFICATES_END', flush=True)
