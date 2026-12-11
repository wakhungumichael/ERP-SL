"""Exercise the prior EDRMS database baseline in a NEW isolated SQLite database.

Usage: python scripts/verify-product-upgrade.py output/products/EXPORTED-PRODUCT
Never reads or migrates the operator's database or private configuration.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import uuid

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('export')
args = parser.parse_args()
source = Path(args.export).resolve()
if not source.is_relative_to(root / 'output/products'):
    parser.error('Select an isolated export below output/products.')
manifest = json.loads((source / 'PRODUCT.json').read_text())
if manifest['product'] != 'edrms':
    parser.error('The previous-baseline fixture currently supports EDRMS only.')
qa = root / 'output/product-verification' / ('upgrade-' + str(uuid.uuid4()))
qa.mkdir(parents=True)
os.environ.update(DJANGO_SETTINGS_MODULE='SL_ERP.settings', SL_PRODUCT_PROFILE='edrms',
    SL_PRODUCT_LICENSE_REQUIRED='false', SL_PRODUCT_AUTHORITY_ENABLED='false',
    DATABASE_URL='sqlite:///' + (qa / 'database.sqlite3').as_posix(),
    RECORDS_STORAGE_ROOT=str(qa / 'records'), SL_DEPLOYMENT_ID=str(uuid.uuid4()),
    SECRET_KEY=uuid.uuid4().hex, DEBUG='true', PYTHONDONTWRITEBYTECODE='1')
sys.dont_write_bytecode = True
sys.path.insert(0, str(source / 'backend'))
import django
django.setup()
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from datetime import timedelta

executor = MigrationExecutor(connection)
latest = executor.loader.graph.leaf_nodes()
baseline = {
    'Platform_Core': '0002_product_distribution_control',
    'SL_Records': '0003_classification_additional_parents',
}
previous = [(app, baseline.get(app, name)) for app, name in latest]
executor.migrate(previous)
executor = MigrationExecutor(connection)
assert all(node in executor.loader.applied_migrations for node in previous)
assert all(node not in executor.loader.applied_migrations
           for node in executor.loader.graph.nodes
           if node[0] in baseline and node[1] > baseline[node[0]])
apps = executor.loader.project_state(previous).apps
user = apps.get_model('auth', 'User').objects.create(username='upgrade.fixture')
tenant = apps.get_model('Platform_Core', 'Tenant').objects.create(code='upgrade', name='Upgrade fixture')
document = apps.get_model('SL_Records', 'Document').objects.create(tenant=tenant, reference='UPGRADE-1', title='Preserved document',
    owner=user, created_by=user, current_version=1)
document_uid = uuid.uuid4()
apps.get_model('SL_Records', 'DocumentIdentity').objects.create(document=document, uid=document_uid)
content = b'Existing private document before upgrade'
blob = qa / 'records/existing.txt'; blob.parent.mkdir(); blob.write_bytes(content)
checksum = hashlib.sha256(content).hexdigest()
apps.get_model('SL_Records', 'DocumentVersion').objects.create(document=document, number=1, file=str(blob),
    original_name='existing.txt', size_bytes=len(content), sha256=checksum, uploaded_by=user, change_reason='Initial capture')
expiry = timezone.now() + timedelta(days=200)
key = apps.get_model('Platform_Core', 'LicenseKey').objects.create(tenant=tenant, license_key='synthetic-retained-key', status='active', expiry_date=expiry)
product = apps.get_model('Platform_Core', 'ProductDefinition').objects.create(code='upgrade-product',name='Upgrade product',modules=['records'])
deployment = uuid.uuid4()
release = apps.get_model('Platform_Core', 'ProductRelease').objects.create(product=product, tenant=tenant, deployment_id=deployment,
    version='previous', profile='edrms', modules=['platform-core','records'], status='succeeded',source_revision='a'*40)
entitlement = apps.get_model('Platform_Core', 'ProductEntitlement').objects.create(product=product,release=release,license=key,
    deployment_id=deployment, modules=['platform-core','records'],validation_mode='online',renewal_mode='manual')
executor = MigrationExecutor(connection)
executor.migrate(latest)
from Platform_Core.models import LicenseKey, ProductUpdateState, ProductEntitlement
from SL_Records.models import Document, DocumentIdentity, DocumentVersion
assert Document.objects.get(pk=document.pk).title == 'Preserved document'
assert DocumentIdentity.objects.get(document_id=document.pk).uid == document_uid
version = DocumentVersion.objects.get(document_id=document.pk)
assert version.sha256 == checksum and Path(version.file.name).read_bytes() == content
assert LicenseKey.objects.get(pk=key.pk).expiry_date == expiry
assert LicenseKey.objects.get(pk=key.pk).license_key == 'synthetic-retained-key'
assert ProductUpdateState.objects.count() == 0
preserved = ProductEntitlement.objects.get(pk=entitlement.pk)
assert preserved.license_id == key.pk and preserved.release_id == release.pk and preserved.deployment_id == deployment
assert preserved.modules == ['platform-core','records'] and preserved.reported_release_id is None and preserved.last_update_check_at is None
(qa / 'upgrade-result.json').write_text(json.dumps({'status': 'passed', 'baseline': 'Core 0002 / Records 0003',
    'target': next(name for app,name in latest if app == 'Platform_Core'), 'document_uuid_preserved': True, 'document_bytes_preserved': True, 'licence_expiry_preserved': True, 'entitlement_binding_preserved': True}, indent=2))
print('PASS: previous standalone baseline upgraded; document UUID, file bytes, licence key and annual expiry preserved. Report: ' + str(qa / 'upgrade-result.json'))
