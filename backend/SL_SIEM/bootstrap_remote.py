"""Export only configured bootstrap API credentials, encrypted to an ephemeral key.

Executed through an administrator's verified SSH session. Plaintext credentials
stay in process memory and are never printed or placed in command arguments.
"""
import base64
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def inspect_environment(container):
    """Use existing Docker access; only Docker needs elevated permissions."""
    inspect = ['docker', 'inspect', '--format', '{{json .Config.Env}}', container]
    commands = [inspect]
    if shutil.which('sudo'):
        commands.append(['sudo', '-n', *inspect])
    for command in commands:
        result = subprocess.run(command, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=10, check=False)
        if result.returncode == 0:
            return result.stdout
    if not shutil.which('sudo'):
        raise ValueError('Docker access is required.')
    # Inherit the terminal for sudo's hidden password prompt, never stdin/stdout
    # credentials. Do not grant root access to the Python interpreter.
    result = subprocess.run(['sudo', '-p', '[sudo] password for %u: ', *inspect],
        stdout=subprocess.PIPE, timeout=120, check=True)
    return result.stdout


def collect(options):
    container = options['container']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', container):
        raise ValueError('Invalid Manager container name.')
    if not shutil.which('docker') or not shutil.which('openssl'):
        raise ValueError('This helper requires Docker and OpenSSL on the SSH host.')
    environment_bytes = inspect_environment(container)
    if len(environment_bytes) > 131072:
        raise ValueError('Container configuration exceeds the collection limit.')
    environment = dict(item.split('=', 1) for item in json.loads(environment_bytes) if '=' in item)
    fields = {'manager_user': 'API_USERNAME', 'manager_password': 'API_PASSWORD',
        'indexer_user': 'INDEXER_USERNAME', 'indexer_password': 'INDEXER_PASSWORD'}
    credentials = {key: environment.get(variable, '') for key, variable in fields.items()}
    if not all(isinstance(value, str) and 0 < len(value) <= 4096 for value in credentials.values()):
        raise ValueError('The Manager container does not contain all four configured API bootstrap credentials. Use manual administrator login instead.')
    data = json.dumps({'nonce': options['nonce'], **credentials}).encode()
    if len(data) > 12288:
        raise ValueError('Configured bootstrap credentials exceed the encrypted exchange limit.')
    pieces = [data[offset:offset + 128] for offset in range(0, len(data), 128)]
    encrypted = []
    with tempfile.TemporaryDirectory(prefix='sl-siem-public-key-') as directory:
        public_key = Path(directory) / 'recipient-public.pem'
        public_key.write_text(options['public_key'], encoding='ascii')
        for index, piece in enumerate(pieces):
            label = (options['nonce'] + ':' + str(index) + ':' + str(len(pieces))).encode().hex()
            result = subprocess.run(['openssl', 'pkeyutl', '-encrypt', '-pubin', '-inkey', str(public_key),
                '-pkeyopt', 'rsa_padding_mode:oaep', '-pkeyopt', 'rsa_oaep_md:sha256',
                '-pkeyopt', 'rsa_mgf1_md:sha256', '-pkeyopt', 'rsa_oaep_label:' + label],
                input=piece, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True)
            encrypted.append(base64.b64encode(result.stdout).decode())
    return {'chunks': encrypted}


if __name__ == '__main__':
    try:
        encrypted_result = collect(OPTIONS)
        print('SL_SIEM_BOOTSTRAP_BEGIN', flush=True)
        print(base64.b64encode(json.dumps(encrypted_result).encode()).decode(), flush=True)
        print('SL_SIEM_BOOTSTRAP_END', flush=True)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print('Bootstrap lookup failed. Check sudo access, the Manager container name and its configured API credentials. No passwords were exported in plaintext.', flush=True)
        raise SystemExit(1)
