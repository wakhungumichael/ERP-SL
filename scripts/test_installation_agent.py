"""Failure-injection tests for host update coordination; no Docker or client data."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile
import hashlib
import os

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('installation_agent', ROOT / 'deployment/products/installation-agent.py')
agent = importlib.util.module_from_spec(spec); spec.loader.exec_module(agent)


@unittest.skipIf(os.name != 'posix', 'The host agent targets Linux; run coordination tests on Linux.')
class HostInstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        old = self.base / 'releases/old'; old.mkdir(parents=True)
        (self.base / 'current').symlink_to(old, target_is_directory=True)
        (old / 'deployment/products').mkdir(parents=True)
        shutil.copyfile(ROOT / 'deployment/products/prepare-update.py', old / 'deployment/products/prepare-update.py')
        shutil.copyfile(ROOT / 'deployment/products/installation-agent.py', old / 'deployment/products/installation-agent.py')
        (old / '.env').write_text('SYNTHETIC_CONFIGURATION=preserved\n')
        self.manifest = {'product': 'edrms', 'modules': ['platform-core', 'records'], 'migration_family': 'edrms',
                         'release': {'id': str(uuid.uuid4()), 'version': 'old', 'product_code': 'edrms'}}
        (old / 'PRODUCT.json').write_text(json.dumps(self.manifest))
        self.manifest['release'] = {'id': str(uuid.uuid4()), 'version': 'next', 'product_code': 'edrms', 'source_revision': 'a' * 40}
        self.manifest['files'] = []
        self.archive = self.base / 'fixture.zip'
        with zipfile.ZipFile(self.archive, 'w') as bundle: bundle.writestr('PRODUCT.json', json.dumps(self.manifest))
        self.job = {'id': str(uuid.uuid4()), 'release': {'release_id': self.manifest['release']['id'], 'source_revision': 'a' * 40,
                    'sha256': hashlib.sha256(self.archive.read_bytes()).hexdigest()}}
        self.job['archive_path'] = '/app/backend/private_config/update-installer/' + self.job['id'] + '.zip'
        config = self.base / 'config.json'; config.write_text(json.dumps({'base': str(self.base), 'project': 'synthetic-test'})); config.chmod(0o600)
        self.installer = agent.Installer(config)
        self.calls, self.phases = [], []
        self.failed_at = None
        self.installer.health = self.health
        self.installer.compose = self.compose
        self.installer.command = self.command
        self.installer.bridge = lambda *args, **kwargs: {'ready': True}
        self.installer.phase = lambda job, phase, **kwargs: self.phases.append(phase)
        self.disk = patch.object(agent.shutil, 'disk_usage', return_value=type('Space', (), {'free': 10 * 1024**3})())
        self.disk.start(); self.addCleanup(self.disk.stop)

    def health(self):
        if self.failed_at == 'health' and 'verifying' in self.phases and 'rollback-start' not in self.calls:
            raise RuntimeError('Injected unhealthy candidate')

    def compose(self, release, *args, **kwargs):
        self.calls.append(args)
        if args[:3] == ('ps', '-q', 'backend'): return 'synthetic-container'
        if args and args[0] == 'ps': return 'synthetic-container'
        if args and args[0] == 'build' and self.failed_at == 'build': raise RuntimeError('Injected build failure')
        if args and args[0] == 'up' and args[-2:] == ('worker', 'beat') and self.failed_at == 'activation': raise RuntimeError('Injected writer activation failure')
        if args and args[-1] == '--noinput' and self.failed_at == 'migration': raise RuntimeError('Injected failed migration')
        if args and args[0] == 'stop' and 'backend' in args: self.calls.append('rollback-start')

    def command(self, args, **kwargs):
        args = [str(value) for value in args]
        if args[:2] == ['docker', 'inspect']: return 'sha256:synthetic-retained-runtime'
        if args[:2] == ['docker', 'cp']: shutil.copyfile(self.archive, args[-1])
        elif len(args) > 1 and args[1].endswith('prepare-update.py'):
            target = Path(args[args.index('--output') + 1]); target.mkdir()
            (target / '.env').write_text('SYNTHETIC_CONFIGURATION=preserved\n')
            (target / 'PRODUCT.json').write_text(json.dumps(self.manifest))
        elif len(args) > 1 and args[1].endswith('backup-before-update.py'):
            target = Path(args[args.index('--output') + 1]); target.mkdir(parents=True)
            (target / 'BACKUP_COMPLETE.json').write_text('{}')

    def test_success_switches_only_after_verification_and_retains_existing_environment(self):
        self.installer.install(self.job)
        self.assertEqual(self.phases, ['waiting_for_editors', 'backing_up', 'installing', 'verifying', 'succeeded'])
        self.assertEqual((self.base / 'current').resolve().name, 'update-' + self.job['id'])
        self.assertEqual(((self.base / 'current') / '.env').read_text(), 'SYNTHETIC_CONFIGURATION=preserved\n')
        self.assertTrue(json.loads((self.installer.private / self.job['id'] / 'journal.json').read_text())['finished'])

    def test_build_failure_keeps_original_release_and_never_starts_migrations_or_database_restore(self):
        self.failed_at = 'build'
        with self.assertRaises(RuntimeError): self.installer.install(self.job)
        self.assertEqual((self.base / 'current').resolve().name, 'old')
        self.assertEqual(self.phases, ['failed'])
        self.assertFalse(any(isinstance(call, tuple) and '--noinput' in call for call in self.calls))
        self.assertFalse(any(isinstance(call, tuple) and call[:3] == ('exec', '-T', 'db') for call in self.calls))

    def test_failed_migration_and_failed_health_restore_database_and_storage_before_starting_old_code(self):
        for failure in ['migration', 'health']:
            with self.subTest(failure=failure):
                self.failed_at = failure
                # Each retry has its own private job and backup.
                self.job['id'] = str(uuid.uuid4()); self.job['archive_path'] = '/app/backend/private_config/update-installer/' + self.job['id'] + '.zip'
                self.calls.clear(); self.phases.clear()
                with self.assertRaises(RuntimeError): self.installer.install(self.job)
                self.assertEqual(self.phases[-1], 'rolled_back')
                self.assertEqual((self.base / 'current').resolve().name, 'old')
                database_restore = next(i for i, call in enumerate(self.calls) if isinstance(call, tuple) and call[:3] == ('exec', '-T', 'db') and 'dropdb' in str(call))
                storage_restore = next(i for i, call in enumerate(self.calls) if isinstance(call, tuple) and 'archive.extractall' in str(call))
                restart = max(i for i, call in enumerate(self.calls) if isinstance(call, tuple) and call[:2] == ('up', '-d'))
                self.assertLess(database_restore, storage_restore)
                self.assertLess(storage_restore, restart)

    def test_archive_identity_failure_never_builds_or_stops_applications(self):
        self.job['release']['sha256'] = '0' * 64
        with self.assertRaises(ValueError): self.installer.install(self.job)
        self.assertEqual(self.phases, ['failed'])
        self.assertFalse(any(isinstance(call, tuple) and call[0] in ['build', 'stop'] for call in self.calls))

    def test_writer_activation_failure_requires_operator_and_never_overwrites_new_work(self):
        self.failed_at = 'activation'
        with self.assertRaises(RuntimeError): self.installer.install(self.job)
        self.assertIn('recovery_required', self.phases)
        self.assertEqual((self.base / 'current').resolve().name, 'update-' + self.job['id'])
        self.assertFalse(any(isinstance(call, tuple) and call[:3] == ('exec', '-T', 'db') for call in self.calls))
        self.assertFalse(json.loads((self.installer.private / self.job['id'] / 'journal.json').read_text())['finished'])


if __name__ == '__main__': unittest.main()
