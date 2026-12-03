import hashlib
import io
import json
from pathlib import Path
import tempfile
import uuid
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
import requests

from Platform_Core.models import Tenant, ProductDefinition, ProductRelease, ProductUpdateState
from Platform_Core.product_releases import issue_entitlement
from Platform_Core.product_licensing import encode, public_key
from Platform_Core.product_updates import (signed_notice, verify_notice, check_updates, approved_download, update_status)


class RemoteResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.raw = self

    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size, decode_content=False): return self.data[:size]
    def iter_content(self, size): yield self.data


@override_settings(SL_PRODUCT_AUTHORITY_ENABLED=True, SL_PRODUCT_LICENSE_REQUIRED=False,
    SL_PRODUCT_PROFILE="erp", SL_LICENSE_SIGNING_KEY_FILE="")
class ProductUpdateTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        private = Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        self.key_settings = override_settings(SL_LICENSE_SIGNING_KEY=encode(private))
        self.key_settings.enable(); self.addCleanup(self.key_settings.disable)
        self.trusted = public_key()
        self.admin = get_user_model().objects.create_user("update.admin", is_superuser=True)
        self.member = get_user_model().objects.create_user("update.member")
        self.client = APIClient(); self.client.force_authenticate(self.admin)
        self.tenant = Tenant.objects.create(code="updates", name="Update client", is_active=True, status="active")
        self.product = ProductDefinition.objects.create(code="updates", name="Updates", modules=["records"])
        self.deployment = uuid.uuid4()
        self.old = self.release("1")
        self.entitlement = issue_entitlement(self.old, self.admin)
        self.candidate = self.release("2")
        self.directory = tempfile.TemporaryDirectory(); self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name) / "backend"
        (self.base / "SL_ERP").mkdir(parents=True)
        (self.base / "SL_ERP/distribution.json").write_text(json.dumps({"migration_family": "edrms", "release": {
            "id": str(self.old.uid), "version": "1", "product_code": self.product.code}}))

    def release(self, version, **kwargs):
        return ProductRelease.objects.create(product=self.product, tenant=self.tenant, deployment_id=self.deployment,
            version=version, modules=kwargs.pop("modules", ["platform-core", "records"]), profile="edrms",
            policy={"offline_grace_days": 3, "validation_mode": "online", "renewal_mode": "manual"},
            status="succeeded", source_revision="a" * 40, release_notes="Upgrade with a backup.",
            archive_sha256=hashlib.sha256(b"verified update").hexdigest(), archive_bytes=len(b"verified update"), **kwargs)

    def feed(self, **kwargs):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="ProductLicense " + self.entitlement.license.license_key)
        return client.post("/api/platform/product-updates/check/", {
            "deployment_id": str(self.deployment), "installed_release_id": str(self.old.uid), **kwargs}, format="json")

    def installed(self):
        return override_settings(BASE_DIR=self.base, SL_PRODUCT_AUTHORITY_ENABLED=False, SL_PRODUCT_PROFILE="edrms",
            SL_PRODUCT_MODULES=["records", "platform-core"], SL_DEPLOYMENT_ID=str(self.deployment),
            SL_LICENSE_PUBLIC_KEY=self.trusted, SL_LICENSE_KEY="private-client-key",
            SL_LICENSE_CERTIFICATE_FILE=str(self.base / 'private_config/product.license'),
            SL_LICENSE_AUTHORITY_URL="https://authority.example")

    def test_only_explicitly_published_compatible_newer_builds_are_offered(self):
        self.assertIsNone(self.feed().data["notice"])
        self.candidate.published_at = timezone.now(); self.candidate.save()
        wrong = self.release("3", modules=["platform-core", "hr-payroll"], published_at=timezone.now())
        response = self.feed()
        self.assertEqual(response.status_code, 200)
        with self.installed():
            self.assertEqual(verify_notice(response.data["notice"])["release_id"], str(self.candidate.uid))
        self.assertIsNone(self.feed(installed_release_id=str(self.candidate.uid)).data["notice"])
        self.entitlement.license.status = "revoked"; self.entitlement.license.save()
        self.assertEqual(self.feed().status_code, 403)

    def test_publication_requires_verified_archive_and_does_not_install_or_renew(self):
        archive = Path(self.directory.name) / "update.zip"; archive.write_bytes(b"verified update")
        expiry = self.entitlement.license.expiry_date
        path = f"/api/platform/product-releases/{self.candidate.pk}/publication/"
        with patch("Platform_API.modules.platform.product_updates.archive_path", return_value=archive):
            self.assertEqual(self.client.post(path, {"publish": True, "release_notes": ""}, format="json").status_code, 400)
            self.assertEqual(self.client.post(path, {"publish": True, "release_notes": "Tested upgrade."}, format="json").status_code, 200)
            self.assertIsNotNone(self.feed().data["notice"])
            self.assertEqual(self.client.post(path, {"publish": False}, format="json").status_code, 200)
            self.assertIsNone(self.feed().data["notice"])
        self.entitlement.license.refresh_from_db(); self.assertEqual(expiry, self.entitlement.license.expiry_date)

    def test_signed_notices_reject_tampering_wrong_deployment_modules_and_expiry(self):
        notice = signed_notice(self.candidate, self.entitlement)
        with self.installed():
            self.assertEqual(verify_notice(notice)["version"], "2")
            with self.assertRaises(ValidationError): verify_notice(notice[:-5] + "AAAAA")
            with override_settings(SL_DEPLOYMENT_ID=str(uuid.uuid4())):
                with self.assertRaises(ValidationError): verify_notice(notice)
            with override_settings(SL_PRODUCT_MODULES=["platform-core"]):
                with self.assertRaises(ValidationError): verify_notice(notice)
            self.product.code = "different-product"; self.product.save()
            with self.assertRaises(ValidationError): verify_notice(signed_notice(self.candidate, self.entitlement))
            self.product.code = "updates"; self.product.save()
            with patch("Platform_Core.product_updates.time.time", return_value=9999999999):
                with self.assertRaises(ValidationError): verify_notice(notice)

    def test_check_and_approved_download_verify_bytes_without_marking_installed(self):
        notice = signed_notice(self.candidate, self.entitlement)
        with self.installed(), patch("Platform_Core.product_updates.requests.post", side_effect=[
                RemoteResponse(json.dumps({"notice": notice}).encode()), RemoteResponse(b"verified update")]) as remote:
            target, release = approved_download(str(self.candidate.uid))
            self.assertEqual(target.read(), b"verified update"); target.close()
            state = update_status()
            self.assertEqual(state["installation"]["release"]["version"], "1")
            self.assertEqual(str(state["approved_release"]), str(self.candidate.uid))
            for call in remote.call_args_list:
                self.assertFalse(call.kwargs["allow_redirects"])
                self.assertTrue(call.args[0].startswith("https://authority.example/"))

    def test_corrupted_download_and_unavailable_checks_never_approve(self):
        notice = signed_notice(self.candidate, self.entitlement)
        with self.installed(), patch("Platform_Core.product_updates.requests.post", side_effect=[
                RemoteResponse(json.dumps({"notice": notice}).encode()), RemoteResponse(b"tampered")]):
            with self.assertRaises(ValidationError): approved_download(str(self.candidate.uid))
        self.assertIsNone(ProductUpdateState.objects.get(pk=1).approved_at)
        with self.installed(), patch("Platform_Core.product_updates.requests.post", side_effect=requests.ConnectionError("private diagnostic")):
            state = check_updates()
            self.assertEqual(state.available, {})
            self.assertNotIn("private diagnostic", state.error)

    def test_ordinary_users_cannot_approve_or_publish(self):
        self.client.force_authenticate(self.member)
        for path in ["installation-updates/", "installation-updates/download/", "installation-updates/install/", f"product-releases/{self.candidate.pk}/publication/"]:
            self.assertEqual(self.client.post("/api/platform/" + path, {}, format="json").status_code, 403)

    def test_admin_installation_requires_online_agent_and_records_only_verified_approval(self):
        from Platform_Core.product_installation import heartbeat, claim_installation, installation_progress, read_state, agent_status
        agent = str(uuid.uuid4())
        with self.installed():
            response = self.client.post('/api/platform/installation-updates/install/', {'release_id': str(self.candidate.uid)}, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertFalse(read_state('installation.json'))
            heartbeat(agent)
            notice = signed_notice(self.candidate, self.entitlement)
            with patch('Platform_Core.product_updates.requests.post', side_effect=[RemoteResponse(json.dumps({'notice': notice}).encode()), RemoteResponse(b'verified update')]):
                response = self.client.post('/api/platform/installation-updates/install/', {'release_id': str(self.candidate.uid)}, format='json')
            self.assertEqual(response.status_code, 202, response.data)
            self.assertEqual(response.data['job']['status'], 'queued')
            self.assertNotIn('notice', response.data['job'])
            self.assertNotIn('archive_path', response.data['job'])
            job = claim_installation(agent)
            self.assertEqual(job['release']['release_id'], str(self.candidate.uid))
            self.assertIsNone(claim_installation(str(uuid.uuid4())))
            with self.assertRaises(ValidationError): installation_progress(job['id'], str(uuid.uuid4()), 'installing')
            with self.assertRaises(ValidationError): installation_progress(job['id'], agent, 'succeeded')
            installation_progress(job['id'], agent, 'failed')
            self.assertEqual(agent_status()['job']['status'], 'failed')
            self.assertEqual(update_status()['installation']['release']['version'], '1')

    def test_agent_rechecks_private_approved_archive_before_installation(self):
        from Platform_Core.product_installation import heartbeat, approve_installation, claim_installation, read_state, state_root
        agent = str(uuid.uuid4())
        with self.installed():
            heartbeat(agent)
            notice = signed_notice(self.candidate, self.entitlement)
            with patch('Platform_Core.product_updates.requests.post', side_effect=[RemoteResponse(json.dumps({'notice': notice}).encode()), RemoteResponse(b'verified update')]):
                approve_installation(str(self.candidate.uid), self.admin)
            job = read_state('installation.json')
            (state_root() / (job['id'] + '.zip')).write_bytes(b'tampered update')
            with self.assertRaises(ValidationError): claim_installation(agent)

    def test_update_maintenance_blocks_new_writes_and_allows_editor_completion_before_backup(self):
        from django.test import RequestFactory
        from django.http import HttpResponse
        from Platform_Core.product_installation import write_state
        from Platform_Core.product_licensing import ProductLicenseMiddleware
        middleware = ProductLicenseMiddleware(lambda request: HttpResponse('synthetic test'))
        factory = RequestFactory()
        with self.installed():
            write_state('installation.json', {'status': 'waiting_for_editors'})
            self.assertEqual(middleware(factory.post('/api/records/documents/1/onlyoffice/')).status_code, 503)
            self.assertEqual(middleware(factory.post('/api/records/onlyoffice-sessions/'+str(uuid.uuid4())+'/callback/')).status_code, 200)
            write_state('installation.json', {'status': 'verifying'})
            self.assertEqual(middleware(factory.post('/api/records/documents/')).status_code, 503)
            self.assertEqual(middleware(factory.get('/api/platform/auth/me/')).status_code, 200)
            self.assertEqual(middleware(factory.get('/api/platform/installation-updates/')).status_code, 200)
            self.assertEqual(middleware(factory.get('/api/healthz')).status_code, 200)
            write_state('installation.json', {'status': 'succeeded'})
            self.assertEqual(middleware(factory.post('/api/records/documents/')).status_code, 200)

    def test_unknown_baseline_and_foreign_deployment_are_rejected(self):
        self.assertEqual(self.feed(installed_release_id=str(uuid.uuid4())).status_code, 400)
        self.assertEqual(self.feed(deployment_id=str(uuid.uuid4())).status_code, 403)

    def test_central_listing_reports_actual_baseline_without_renewing_license(self):
        expiry = self.entitlement.license.expiry_date
        self.assertEqual(self.feed().status_code, 200)
        response = self.client.get(f"/api/platform/product-entitlements/{self.entitlement.pk}/")
        self.assertEqual(response.data["reported_version"], "1")
        self.assertIsNotNone(response.data["last_update_check_at"])
        self.entitlement.refresh_from_db()
        checked_at = self.entitlement.last_update_check_at
        self.assertEqual(self.feed(installed_release_id=str(uuid.uuid4())).status_code, 400)
        self.entitlement.refresh_from_db()
        self.assertEqual(self.entitlement.last_update_check_at, checked_at)
        self.assertEqual(self.entitlement.reported_release_id, self.old.pk)
        self.entitlement.license.refresh_from_db()
        self.assertEqual(self.entitlement.license.expiry_date, expiry)

    def test_automatic_checks_only_run_on_configured_licensed_client(self):
        from Platform_Core.tasks import check_product_updates
        with patch("Platform_Core.product_updates.check_updates") as check:
            self.assertEqual(check_product_updates(), "not_configured")
            check.assert_not_called()
