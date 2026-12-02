"""Archive staging boundary checks; no customer files or Docker calls."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location('prepare_update', Path(__file__).parent.parent / 'deployment/products/prepare-update.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class UpdateArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.current = self.root / 'old'; self.current.mkdir()
        self.old = {'product': 'edrms', 'modules': ['platform-core', 'records'], 'migration_family': 'edrms',
                    'release': {'id': 'old-release', 'version': '5', 'product_code': 'client-edrms'}}
        (self.current / 'PRODUCT.json').write_text(json.dumps(self.old))
        self.new = copy.deepcopy(self.old)
        self.new['release'].update(id='new-release', version='6')
        content = b'new product source'
        self.new['files'] = [{'path': 'backend/source.py', 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}]
        self.files = {'backend/source.py': content}

    def archive(self, extra=()):
        target = self.root / 'update.zip'
        with zipfile.ZipFile(target, 'w') as bundle:
            bundle.writestr('PRODUCT.json', json.dumps(self.new))
            for name, data in [*self.files.items(), *extra]: bundle.writestr(name, data)
        return target, hashlib.sha256(target.read_bytes()).hexdigest()

    def test_valid_archive_and_wrong_checksum(self):
        target, digest = self.archive()
        self.assertEqual(helper.verify(self.current, target, digest)['release']['version'], '6')
        with self.assertRaisesRegex(ValueError, 'SHA256'): helper.verify(self.current, target, '0' * 64)

    def test_different_modules_profile_migration_family_and_product_rejected(self):
        for field, value in [('modules', ['platform-core']), ('product', 'erp'), ('migration_family', 'erp')]:
            with self.subTest(field=field):
                old = self.new[field]; self.new[field] = value
                with self.assertRaisesRegex(ValueError, 'differ'): helper.verify(self.current, *self.archive())
                self.new[field] = old
        self.new['release']['product_code'] = 'another-product'
        with self.assertRaisesRegex(ValueError, 'Product code'): helper.verify(self.current, *self.archive())

    def test_unsafe_paths_and_extra_private_configuration_rejected(self):
        for name in ['../escape.py', '/absolute.py', 'C:/escape.py', 'backend\\escape.py', './alias.py', '.env']:
            with self.subTest(name=name), self.assertRaises(ValueError): helper.verify(self.current, *self.archive([(name, b'unsafe')]))

    def test_corrupted_inventory_and_same_or_unversioned_release_rejected(self):
        self.files['backend/source.py'] = b'tampered'
        with self.assertRaisesRegex(ValueError, 'verification'): helper.verify(self.current, *self.archive())
        self.new['release']['id'] = 'old-release'
        with self.assertRaisesRegex(ValueError, 'already installed'): helper.verify(self.current, *self.archive())
        self.new['release'] = None
        with self.assertRaisesRegex(ValueError, 'versioned'): helper.verify(self.current, *self.archive())


if __name__ == '__main__': unittest.main()
