"""Linux Docker host agent for administrator-approved product updates.

Run as the installation operator, separately from the web application. The
operator-owned config selects paths, Compose overlays and trusted health URLs.
HTTP clients can only approve a signed release, never supply host commands.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from urllib.request import ProxyHandler, HTTPSHandler, build_opener
import uuid

APPS = ['backend', 'worker', 'beat', 'frontend']


def atomic_json(path, value):
    temporary = path.with_suffix('.new')
    with temporary.open('w') as out:
        os.chmod(temporary, 0o600)
        json.dump(value, out)
        out.flush(); os.fsync(out.fileno())
    os.replace(temporary, path)


class Installer:
    def __init__(self, config_path):
        self.config_path = Path(config_path).absolute()
        if self.config_path.is_symlink() or self.config_path.stat().st_mode & 0o022:
            raise ValueError('Installer configuration must be operator-owned and not group/world writable.')
        self.config = json.loads(self.config_path.read_text())
        self.base = Path(self.config['base']).resolve()
        self.project = self.config['project']
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', self.project):
            raise ValueError('Invalid existing Compose project.')
        self.private = self.base / 'private/update-agent'
        self.private.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.identity = self.private / 'identity.json'
        if not self.identity.exists():
            atomic_json(self.identity, {'id': str(uuid.uuid4())})
        self.agent_id = str(uuid.UUID(json.loads(self.identity.read_text())['id']))
        self.log = None
        self.keep_heartbeat = threading.Event()
        self.keep_heartbeat.set()

    def current(self):
        current = (self.base / 'current').resolve(strict=True)
        if not current.is_relative_to(self.base / 'releases') or not (current / 'PRODUCT.json').is_file():
            raise ValueError('The current release pointer is invalid.')
        return current

    def command(self, arguments, *, capture=False, timeout=3600):
        result = subprocess.run([str(value) for value in arguments], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        if self.log:
            # Logs remain private on the installation. Never return subprocess
            # diagnostics, environment or signed notices through the HTTP API.
            self.log.write(result.stdout); self.log.write(result.stderr); self.log.flush()
        if result.returncode:
            raise RuntimeError('Installation command failed; inspect the private operator log.')
        return result.stdout.decode('utf-8').strip() if capture else None

    def compose(self, release, *args, capture=False, override=None):
        command = ['docker', 'compose', '--project-name', self.project, '--env-file', str(release / '.env')]
        for file in self.config.get('compose_files', ['{release}/deployment/products/compose.yml']):
            command.extend(['-f', file.replace('{release}', str(release))])
        if override:
            command.extend(['-f', str(override)])
        return self.command([*command, *args], capture=capture)

    def bridge(self, action, *args, release=None, offline=False):
        release = release or self.current()
        prefix = ['run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'backend'] if offline else ['exec', '-T', 'backend', 'python']
        result = self.compose(release, *prefix, 'backend/manage.py', 'product_installation_agent', action,
                              '--agent-id', self.agent_id, *args, capture=True)
        return json.loads(result)

    def phase(self, job, phase, release=None, offline=False):
        return self.bridge('progress', '--job-id', job['id'], '--phase', phase, release=release, offline=offline)

    def heartbeat_loop(self):
        while self.keep_heartbeat.is_set():
            try:
                self.bridge('heartbeat')
            except Exception:
                pass  # A short application restart is expected during installation.
            self.keep_heartbeat.wait(30) if not self.keep_heartbeat.is_set() else time.sleep(30)

    def switch(self, release):
        pointer = self.base / ('current-' + uuid.uuid4().hex)
        pointer.symlink_to(release)
        os.replace(pointer, self.base / 'current')

    def health(self):
        context = ssl.create_default_context(cafile=self.config.get('health_ca') or None)
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context))
        urls = self.config['health_urls']
        if not urls or any(not url.startswith('https://') for url in urls):
            raise ValueError('Configure trusted HTTPS health URLs.')
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                for url in urls:
                    with opener.open(url, timeout=8) as response:
                        if response.status != 200:
                            raise ValueError('Health check failed.')
                return
            except Exception:
                time.sleep(2)
        raise RuntimeError('Application health checks timed out.')

    def recover(self, job, journal):
        old = Path(journal['current'])
        backup = Path(journal['backup'])
        override = Path(journal['retained'])
        if journal.get('migration_started'):
            if not (backup / 'BACKUP_COMPLETE.json').is_file():
                raise RuntimeError('The matching backup is incomplete.')
            self.compose(old, 'stop', *APPS)
            self.compose(old, 'cp', str(backup / 'database.dump'), 'db:/tmp/sl-agent-restore.dump')
            self.compose(old, 'exec', '-T', 'db', 'sh', '-ec',
                         'case "$POSTGRES_DB" in postgres|template0|template1|"") exit 2;; esac; '
                         'export PGPASSWORD="$POSTGRES_PASSWORD"; '
                         'dropdb -U "$POSTGRES_USER" --maintenance-db=template1 --force "$POSTGRES_DB"; '
                         'createdb -U "$POSTGRES_USER" --maintenance-db=template1 -O "$POSTGRES_USER" "$POSTGRES_DB"; '
                         'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error /tmp/sl-agent-restore.dump')
            self.compose(old, 'exec', '-T', 'db', 'rm', '/tmp/sl-agent-restore.dump')
            restore = """import shutil, tarfile
from pathlib import Path
roots={'private_records','media','private_config'}
with tarfile.open('/backup/private-storage.tar.gz') as archive:
    for item in archive.getmembers():
        path=Path(item.name)
        if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] not in roots or item.issym() or item.islnk():
            raise ValueError('Unsafe backup entry')
    for name in roots:
        root=Path('/app/backend')/name
        if root.exists():
            for child in root.iterdir():
                if child.is_dir() and not child.is_symlink(): shutil.rmtree(child)
                else: child.unlink()
    archive.extractall('/app/backend', filter='data')
"""
            self.compose(old, 'run', '--rm', '--no-deps', '-T', '-v', str(backup) + ':/backup:ro',
                         '--entrypoint', 'python', 'backend', '-c', restore, override=override)
        self.compose(old, 'up', '-d', '--no-build', '--no-deps', *APPS, override=override)
        self.health()
        self.switch(old)
        self.phase(job, 'rolled_back' if journal.get('migration_started') else 'failed', release=old)

    def install(self, job):
        job_id = str(uuid.UUID(job['id']))
        directory = self.private / job_id
        directory.mkdir(mode=0o700)
        with (directory / 'operator.log').open('xb') as log:
            os.chmod(log.name, 0o600)
            self.log = log
            current = self.current()
            candidate = self.base / 'releases' / ('update-' + job_id)
            backup = self.base / 'backups' / ('before-admin-update-' + job_id)
            retained = directory / 'rollback-images.json'
            journal = {'current': str(current), 'candidate': str(candidate), 'backup': str(backup),
                       'retained': str(retained), 'migration_started': False, 'finished': False, 'job': job_id}
            atomic_json(directory / 'journal.json', journal)
            try:
                self.health()
                if shutil.disk_usage(self.base).free < 5 * 1024**3:
                    raise RuntimeError('At least 5 GiB of free disk is required before preparation.')
                path = Path(job['archive_path'])
                if path.name != job_id + '.zip' or str(path.parent) != '/app/backend/private_config/update-installer':
                    raise ValueError('The archive must be in the private installation volume.')
                backend = self.compose(current, 'ps', '-q', 'backend', capture=True)
                archive = directory / 'approved.zip'
                self.command(['docker', 'cp', backend + ':' + str(path), archive])
                os.chmod(archive, 0o600)
                spec = importlib.util.spec_from_file_location('trusted_prepare', current / 'deployment/products/prepare-update.py')
                helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)
                manifest = helper.verify(current, archive, job['release']['sha256'])
                if manifest['release']['id'] != job['release']['release_id'] or manifest['release']['source_revision'] != job['release']['source_revision']:
                    raise ValueError('The package identity differs from the signed approval.')
                images = {}
                for service in APPS:
                    container = self.compose(current, 'ps', '-q', service, capture=True)
                    image = self.command(['docker', 'inspect', '--format', '{{.Image}}', container], capture=True)
                    tag = 'sl-admin-rollback-' + service + ':' + job_id
                    self.command(['docker', 'image', 'tag', image, tag])
                    images[service] = {'image': tag}
                atomic_json(retained, {'services': images})
                self.command([sys.executable, current / 'deployment/products/prepare-update.py', '--current', current,
                              '--archive', archive, '--sha256', job['release']['sha256'], '--output', candidate, '--project-name', self.project])
                # Keep the canonical private environment used by this installation.
                (candidate / '.env').unlink()
                (candidate / '.env').symlink_to((current / '.env').resolve())
                self.compose(candidate, 'config', '--quiet')
                for service in APPS:
                    self.compose(candidate, 'build', service)
                self.phase(job, 'waiting_for_editors')
                self.compose(current, 'stop', 'beat')
                deadline = time.monotonic() + 600
                while not self.bridge('ready')['ready']:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Editors or background work did not finish in ten minutes.')
                    time.sleep(10)
                self.phase(job, 'backing_up')
                self.command([sys.executable, current / 'deployment/products/backup-before-update.py', '--current', current,
                              '--project-name', self.project, '--output', backup])
                if not (backup / 'BACKUP_COMPLETE.json').is_file():
                    raise RuntimeError('The backup did not complete.')
                configuration = backup / 'operator-config'
                configuration.mkdir(mode=0o700)
                shutil.copy2(self.config_path, configuration / 'installation-agent.json')
                for index, name in enumerate(self.config.get('compose_files', [])):
                    if '{release}' not in name:
                        shutil.copy2(name, configuration / ('compose-' + str(index) + '.yml'))
                self.phase(job, 'installing', release=current, offline=True)
                journal['migration_started'] = True
                atomic_json(directory / 'journal.json', journal)
                self.compose(candidate, 'run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'backend', 'backend/manage.py', 'migrate', '--noinput')
                self.compose(candidate, 'up', '-d', '--no-build', '--no-deps', 'backend', 'frontend')
                self.phase(job, 'verifying', release=candidate)
                self.health()
                # Once background writers are released, automatic restore could
                # discard their acknowledged work. Fail closed for an operator
                # instead if activation fails after this commit point.
                journal['committed'] = True
                atomic_json(directory / 'journal.json', journal)
                self.switch(candidate)
                self.compose(candidate, 'up', '-d', '--no-build', '--no-deps', 'worker', 'beat')
                self.phase(job, 'succeeded', release=candidate)
                journal['finished'] = True
                atomic_json(directory / 'journal.json', journal)
            except Exception:
                try:
                    if journal.get('committed'):
                        self.phase(job, 'recovery_required', release=candidate)
                        raise RuntimeError('Activation requires operator recovery; data was not restored over new writes.')
                    elif retained.exists():
                        self.recover(job, journal)
                    else:
                        self.phase(job, 'failed', release=current)
                    journal['finished'] = True
                except Exception:
                    try:
                        self.phase(job, 'recovery_required', release=current, offline=True)
                    except Exception:
                        pass
                atomic_json(directory / 'journal.json', journal)
                raise
            finally:
                self.log = None

    def run(self, once=False):
        import fcntl
        with (self.private / 'agent.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # An interrupted job may have changed the database. Never guess a
            # runtime or silently run another migration after host power loss.
            for path in self.private.glob('*/journal.json'):
                journal = json.loads(path.read_text())
                if not journal.get('finished'):
                    try:
                        self.phase({'id': journal['job']}, 'recovery_required', offline=True)
                    finally:
                        raise RuntimeError('An interrupted update requires operator recovery.')
            threading.Thread(target=self.heartbeat_loop, daemon=True).start()
            running_source = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            while True:
                try:
                    job = self.bridge('claim')
                    if job:
                        self.install(job)
                        new_agent = self.current() / 'deployment/products/installation-agent.py'
                        if hashlib.sha256(new_agent.read_bytes()).hexdigest() != running_source:
                            os.execv(sys.executable, [sys.executable, str(new_agent), '--config', str(self.config_path)])
                except Exception:
                    print('Update agent could not complete a check or installation; review private state/logs.', flush=True)
                if once:
                    return
                time.sleep(15)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--once', action='store_true')
    arguments = parser.parse_args()
    os.umask(0o077)
    Installer(arguments.config).run(arguments.once)
