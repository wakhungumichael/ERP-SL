import json
import tempfile
import uuid
from datetime import datetime, timezone as dt_timezone, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.utils import OperationalError
from django.http import HttpResponse
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from Platform_Core.models import ProductDefinition, ProductRelease, ProductEntitlement, Tenant
from Platform_Core.product_licensing import certificate, encode, public_key, verify_certificate, ProductLicenseMiddleware
from Platform_Core.product_releases import composition, issue_entitlement, next_anniversary, renew_entitlement, process_release


@override_settings(SL_PRODUCT_AUTHORITY_ENABLED=True, SL_PRODUCT_LICENSE_REQUIRED=False,
                   SL_PRODUCT_BUILD_ROOT="", SL_LICENSE_SIGNING_KEY_FILE="")
class ProductAdminTests(TestCase):
    def setUp(self):
        private = Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        self.settings_override = override_settings(SL_LICENSE_SIGNING_KEY=encode(private))
        self.settings_override.enable(); self.addCleanup(self.settings_override.disable)
        self.admin = get_user_model().objects.create_user("product.saas", is_superuser=True, is_staff=True)
        self.member = get_user_model().objects.create_user("product.tenant", is_staff=True)
        self.tenant = Tenant.objects.create(code="product-client", name="Product client", status="active", is_active=True)
        self.product = ProductDefinition.objects.create(code="test-edrms", name="Client EDRMS", modules=["records"])
        self.client = APIClient(); self.client.force_authenticate(self.admin)
        self.deployment = uuid.uuid4()

    def release(self, **values):
        defaults = dict(product=self.product, version=uuid.uuid4().hex, tenant=self.tenant,
            modules=["platform-core", "records"], profile="edrms", deployment_id=self.deployment,
            requested_by=self.admin, source_revision="a" * 40, status="succeeded",
            policy={"validation_mode": "online", "renewal_mode": "manual", "offline_grace_days": 3, "auto_issue": False})
        defaults.update(values)
        return ProductRelease.objects.create(**defaults)

    def entitled(self, **values):
        return issue_entitlement(self.release(**values), self.admin)

    def test_dependencies_and_unsupported_composition(self):
        self.assertEqual(composition(["records"])["profile"], "edrms")
        result = composition(["procurement"])
        self.assertIn("inventory", result["modules"])
        self.assertIn("sales", result["modules"])
        self.assertIn("budgeting", result["modules"])
        self.assertFalse(result["ready"])
        for value in [[], "records", ["unknown"], [None]]:
            with self.assertRaises(ValidationError): composition(value)

    def test_missing_product_schema_returns_actionable_json_in_debug_mode(self):
        with override_settings(DEBUG=True), patch("Platform_API.modules.platform.products.ProductDefinition.objects.all",
                side_effect=OperationalError("no such table: Platform_Core_productdefinition")):
            response = self.client.get("/api/platform/product-definitions/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response.json()["code"], "PRODUCT_SCHEMA_NOT_READY")
        self.assertIn("migrations", response.json()["detail"])
        self.assertNotIn(b"<!doctype", response.content.lower())

    def test_database_outage_returns_sanitized_json_without_schema_claim(self):
        with patch("Platform_API.modules.platform.products.ProductRelease.objects.select_related",
                side_effect=OperationalError("connection failed: private diagnostic detail")):
            response = self.client.get("/api/platform/product-releases/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "PRODUCT_DATABASE_UNAVAILABLE")
        self.assertNotIn(b"private diagnostic detail", response.content)

    def test_tenant_admin_cannot_manage_or_download(self):
        release = self.release()
        for user in [None, self.member]:
            self.client.force_authenticate(user)
            for path in ["product-catalog/", "product-definitions/", "product-releases/", "product-entitlements/", "product-entitlements/1/", f"product-releases/{release.pk}/download/"]:
                self.assertIn(self.client.get("/api/platform/" + path).status_code, [401, 403])
            self.assertIn(self.client.post(f"/api/platform/product-releases/{release.pk}/issue-license/").status_code, [401, 403])

    def test_catalogue_save_and_policy_validation(self):
        response = self.client.post("/api/platform/product-definitions/", {"code": "hr-alone", "name": "HR", "modules": ["hr-payroll"]}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data["resolved"]["ready"])
        self.assertEqual(self.client.patch(f"/api/platform/product-definitions/{self.product.pk}/", {"offline_grace_days": 31}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/platform/product-definitions/{self.product.pk}/", {"code": "changed"}, format="json").status_code, 400)

    def test_queue_requires_clean_source_and_snapshots_definition(self):
        payload = {"product": self.product.pk, "version": "1.0.0", "tenant": self.tenant.pk, "deployment_id": str(self.deployment)}
        with patch("Platform_API.modules.platform.products.builder_ready", return_value={"enabled": True, "clean": False, "revision": "a" * 40, "signing_ready": True}):
            self.assertEqual(self.client.post("/api/platform/product-releases/", payload, format="json").status_code, 400)
        with patch("Platform_API.modules.platform.products.builder_ready", return_value={"enabled": True, "clean": True, "revision": "a" * 40, "signing_ready": True}):
            response = self.client.post("/api/platform/product-releases/", payload, format="json")
            self.assertEqual(response.status_code, 202, response.data)
            self.assertEqual(response.data["modules"], ["platform-core", "records"])
            self.product.modules = ["hr-payroll"]; self.product.save()
            self.assertEqual(ProductRelease.objects.get(pk=response.data["id"]).modules, ["platform-core", "records"])
            self.assertEqual(self.client.post("/api/platform/product-releases/", payload, format="json").status_code, 400)

    def test_annual_issue_is_idempotent_and_never_extends_on_upgrade(self):
        release = self.release()
        first = issue_entitlement(release)
        self.assertEqual(first.license.expiry_date, next_anniversary(first.license.activation_date))
        second = issue_entitlement(self.release())
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.license.expiry_date, second.license.expiry_date)
        self.assertEqual(next_anniversary(datetime(2028, 2, 29, tzinfo=dt_timezone.utc)).day, 28)
        with self.assertRaises(ValidationError): issue_entitlement(self.release(status="failed"))
        with self.assertRaises(ValidationError): issue_entitlement(self.release(modules=["platform-core", "hr-payroll"]))

    def test_release_licence_summary_and_read_only_details_preserve_existing_term(self):
        release = self.release()
        response = self.client.post(f"/api/platform/product-releases/{release.pk}/issue-license/")
        self.assertEqual(response.status_code, 200, response.data)
        item = ProductEntitlement.objects.get(pk=response.data["id"])
        expiry = item.license.expiry_date
        repeat = self.client.post(f"/api/platform/product-releases/{release.pk}/issue-license/")
        self.assertEqual(repeat.data["id"], item.pk)
        self.assertEqual(ProductEntitlement.objects.count(), 1)
        item.license.refresh_from_db()
        self.assertEqual(item.license.expiry_date, expiry)
        upgrade = self.release()
        rows = self.client.get("/api/platform/product-releases/").data["results"]
        for row in rows:
            if row["id"] in [release.pk, upgrade.pk]:
                self.assertEqual(row["licence"]["id"], item.pk)
                self.assertEqual(row["licence"]["status"], "active")
        item.license.status = "revoked"
        item.license.save(update_fields=["status"])
        with override_settings(SL_LICENSE_SIGNING_KEY="", SL_LICENSE_SIGNING_KEY_FILE=""):
            detail = self.client.get(f"/api/platform/product-entitlements/{item.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["license_status"], "revoked")
        self.assertNotIn(item.license.license_key.encode(), detail.content)
        self.assertNotIn("certificate", detail.data)

    def test_release_summary_does_not_link_a_different_module_entitlement(self):
        item = self.entitled()
        mismatch = self.release(modules=["platform-core", "hr-payroll"])
        rows = self.client.get("/api/platform/product-releases/").data["results"]
        self.assertIsNone(next(row for row in rows if row["id"] == mismatch.pk)["licence"])

    def test_signed_certificate_checks_tampering_identity_modules_and_expiry(self):
        item = self.entitled()
        token = certificate(item)
        with override_settings(SL_DEPLOYMENT_ID=str(self.deployment), SL_PRODUCT_PROFILE="edrms", SL_PRODUCT_MODULES=["records", "platform-core"], SL_LICENSE_PUBLIC_KEY=public_key()):
            grant = verify_certificate(token)
            self.assertLessEqual(grant["valid_until"], int((timezone.now() + timedelta(days=4)).timestamp()))
            with self.assertRaises(ValidationError): verify_certificate(token[:-4] + "AAAA")
            with override_settings(SL_DEPLOYMENT_ID=str(uuid.uuid4())):
                with self.assertRaises(ValidationError): verify_certificate(token)
            with override_settings(SL_PRODUCT_MODULES=["hr-payroll", "platform-core"]):
                with self.assertRaises(ValidationError): verify_certificate(token)
            with patch("Platform_Core.product_licensing.timezone.now", return_value=timezone.now() + timedelta(days=5)):
                with self.assertRaises(ValidationError): verify_certificate(token)
        item.validation_mode = "offline"; item.save()
        with override_settings(SL_DEPLOYMENT_ID=str(self.deployment), SL_PRODUCT_PROFILE="edrms", SL_PRODUCT_MODULES=item.modules, SL_LICENSE_PUBLIC_KEY=public_key()):
            grant = verify_certificate(certificate(item))
            self.assertEqual(grant["valid_until"], grant["expires_at"])

    def test_renewal_retries_and_revocation(self):
        item = self.entitled()
        first, second = uuid.uuid4(), uuid.uuid4()
        original = item.license.expiry_date
        renew_entitlement(item.pk, operation_id=first)
        renew_entitlement(item.pk, operation_id=second)
        renewed = renew_entitlement(item.pk, operation_id=first)
        self.assertEqual(renewed.license.expiry_date, next_anniversary(next_anniversary(original)))
        response = self.client.post(f"/api/platform/product-entitlements/{item.pk}/revoke/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        with self.assertRaises(ValidationError): renew_entitlement(item.pk)
        item.refresh_from_db(); item.license.refresh_from_db()
        with self.assertRaises(ValidationError): certificate(item)

    def test_authority_requires_secret_and_matching_deployment(self):
        item = self.entitled()
        client = APIClient()
        endpoint = "/api/platform/product-license/check/"
        self.assertEqual(client.post(endpoint, {"deployment_id": str(self.deployment)}, format="json").status_code, 403)
        client.credentials(HTTP_AUTHORIZATION="ProductLicense " + item.license.license_key)
        self.assertEqual(client.post(endpoint, {"deployment_id": str(uuid.uuid4())}, format="json").status_code, 403)
        response = client.post(endpoint, {"deployment_id": str(self.deployment)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response["Cache-Control"], "no-store")
        item.license.status = "revoked"; item.license.save()
        self.assertEqual(client.post(endpoint, {"deployment_id": str(self.deployment)}, format="json").status_code, 403)

    def test_authority_signing_outage_is_not_reported_as_revocation(self):
        item = self.entitled()
        client = APIClient(); client.credentials(HTTP_AUTHORIZATION="ProductLicense " + item.license.license_key)
        with override_settings(SL_LICENSE_SIGNING_KEY="invalid"):
            response = client.post("/api/platform/product-license/check/", {"deployment_id": str(self.deployment)}, format="json")
            self.assertEqual(response.status_code, 503, response.data)

    def test_inactive_client_cannot_receive_new_annual_licence(self):
        release = self.release()
        self.tenant.is_active = False; self.tenant.save()
        with self.assertRaises(ValidationError): issue_entitlement(release)

    def test_older_releases_and_licences_remain_accessible(self):
        for _ in range(26): self.release(deployment_id=uuid.uuid4())
        response = self.client.get("/api/platform/product-releases/?page=2")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 26)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(self.client.get("/api/platform/product-entitlements/?page=1").data["count"], 0)

    def test_middleware_blocks_api_media_and_admin_without_certificate(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(SL_PRODUCT_LICENSE_REQUIRED=True, SL_LICENSE_CERTIFICATE_FILE=str(Path(directory) / "absent")):
            middleware = ProductLicenseMiddleware(lambda request: HttpResponse("ok"))
            for path in ["/api/records/documents/", "/api/platform/auth/me/", "/media/private.txt", "/admin/"]:
                self.assertEqual(middleware(RequestFactory().get(path)).status_code, 402)
            self.assertEqual(middleware(RequestFactory().get("/api/health/")).status_code, 200)
            self.assertEqual(middleware(RequestFactory().get("/api/healthz")).status_code, 200)

    def test_offline_install_and_middleware_accept_only_verified_certificate(self):
        item = self.entitled()
        with tempfile.TemporaryDirectory() as directory, override_settings(SL_PRODUCT_LICENSE_REQUIRED=True,
            SL_DEPLOYMENT_ID=str(self.deployment), SL_PRODUCT_PROFILE="edrms", SL_PRODUCT_MODULES=item.modules,
            SL_LICENSE_PUBLIC_KEY=public_key(), SL_LICENSE_CERTIFICATE_FILE=str(Path(directory) / "installed.license")):
            source = Path(directory) / "client.license"
            source.write_text(certificate(item), encoding="utf-8")
            call_command("refresh_product_license", certificate=str(source), stdout=StringIO())
            middleware = ProductLicenseMiddleware(lambda request: HttpResponse("ok"))
            self.assertEqual(middleware(RequestFactory().get("/api/records/documents/")).status_code, 200)
            source.write_text("forged", encoding="utf-8")
            with self.assertRaises(CommandError): call_command("refresh_product_license", certificate=str(source), stdout=StringIO())
            self.assertEqual(middleware(RequestFactory().get("/api/records/documents/")).status_code, 200)

    def test_download_rejects_unverified_and_tampered_archives(self):
        release = self.release(status="failed")
        self.assertEqual(self.client.get(f"/api/platform/product-releases/{release.pk}/download/").status_code, 404)
        release.status = "succeeded"; release.archive_sha256 = "a" * 64; release.save()
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "release.zip"; archive.write_bytes(b"tampered")
            with patch("Platform_API.modules.platform.products.archive_path", return_value=archive):
                self.assertEqual(self.client.get(f"/api/platform/product-releases/{release.pk}/download/").status_code, 400)

    @override_settings(SL_PRODUCT_BUILDER_ENABLED=True)
    def test_runner_uses_fixed_arguments_and_removes_authority_secrets_from_environment(self):
        import shutil
        release = self.release(status="queued")
        original = Path(__file__).resolve().parents[1] / "SL_ERP/products.json"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / "backend/SL_ERP").mkdir(parents=True)
            shutil.copyfile(original, root / "backend/SL_ERP/products.json")
            def package(command, **kwargs):
                self.assertNotIn("SL_LICENSE_SIGNING_KEY", kwargs["env"])
                self.assertNotIn("DB_PASSWORD", kwargs["env"])
                self.assertEqual(command[2:4], ["--profile", "edrms"])
                output = Path(command[command.index("--output") + 1]); output.parent.mkdir(parents=True, exist_ok=True)
                output.with_suffix(".zip").write_bytes(b"synthetic verified archive")
                from types import SimpleNamespace
                return SimpleNamespace(returncode=0)
            with override_settings(BASE_DIR=root / "backend"), patch("Platform_Core.product_releases.source_state", return_value={"clean": True, "revision": "a" * 40}), patch("Platform_Core.product_releases.subprocess.run", side_effect=package) as runner:
                result = process_release(release.pk)
                self.assertEqual(result.status, "succeeded", result.failure)
                self.assertEqual(len(result.archive_sha256), 64)
                process_release(release.pk)
                self.assertEqual(runner.call_count, 1)

    def test_automatic_renewal_only_for_opted_in_active_clients(self):
        item = self.entitled()
        item.license.expiry_date = timezone.now() - timedelta(days=2); item.license.save()
        original = item.license.expiry_date
        call_command("product_release_worker", once=True, renew_only=True, stdout=StringIO())
        item.license.refresh_from_db(); self.assertEqual(item.license.expiry_date, original)
        item.renewal_mode = "automatic"; item.save()
        call_command("product_release_worker", once=True, renew_only=True, stdout=StringIO())
        item.license.refresh_from_db(); self.assertGreater(item.license.expiry_date, timezone.now())
        expiry = item.license.expiry_date
        call_command("product_release_worker", once=True, renew_only=True, stdout=StringIO())
        item.license.refresh_from_db(); self.assertEqual(item.license.expiry_date, expiry)

    @override_settings(SL_PRODUCT_BUILDER_ENABLED=True)
    def test_runner_rejects_dirty_and_changed_revision_without_calling_packager(self):
        for state in [{"clean": False, "revision": "a" * 40}, {"clean": True, "revision": "b" * 40}]:
            release = self.release(status="queued")
            with patch("Platform_Core.product_releases.source_state", return_value=state), patch("Platform_Core.product_releases.subprocess.run") as runner:
                self.assertEqual(process_release(release.pk).status, "failed")
                runner.assert_not_called()

    def test_signing_key_can_be_loaded_from_a_private_file(self):
        from Platform_Core.product_licensing import signing_key
        from django.conf import settings
        with tempfile.TemporaryDirectory() as directory:
            private_file = Path(directory) / "authority.key"
            private_file.write_text(settings.SL_LICENSE_SIGNING_KEY, encoding="ascii")
            expected = public_key()
            with override_settings(SL_LICENSE_SIGNING_KEY="", SL_LICENSE_SIGNING_KEY_FILE=str(private_file)):
                self.assertEqual(public_key(), expected)
                private_file.write_text("invalid", encoding="ascii")
                with self.assertRaises(ValidationError): signing_key()
                private_file.unlink()
                with self.assertRaises(ValidationError): signing_key()

    @override_settings(SL_PRODUCT_BUILDER_ENABLED=True)
    def test_separate_committed_checkout_publishes_only_verified_archive(self):
        import shutil
        from Platform_Core.product_releases import archive_path
        release = self.release(status="queued")
        original = Path(__file__).resolve().parents[1] / "SL_ERP/products.json"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            authority, source = root / "authority", root / "source"
            (authority / "backend/SL_ERP").mkdir(parents=True)
            shutil.copyfile(original, authority / "backend/SL_ERP/products.json")
            source.mkdir()
            def package(command, **kwargs):
                self.assertEqual(Path(kwargs["cwd"]), source)
                self.assertNotIn("SL_LICENSE_SIGNING_KEY_FILE", kwargs["env"])
                output = Path(command[command.index("--output") + 1])
                self.assertEqual(output.parent, source / "output/products")
                output.parent.mkdir(parents=True, exist_ok=True)
                output.with_suffix(".zip").write_bytes(b"verified separate source archive")
                from types import SimpleNamespace
                return SimpleNamespace(returncode=0)
            with override_settings(BASE_DIR=authority / "backend", SL_PRODUCT_BUILD_ROOT=str(source)), \
                    patch("Platform_Core.product_releases.source_state", return_value={"clean": True, "revision": "a" * 40}), \
                    patch("Platform_Core.product_releases.subprocess.run", side_effect=package):
                result = process_release(release.pk)
                self.assertEqual(result.status, "succeeded", result.failure)
                self.assertEqual(archive_path(result).read_bytes(), b"verified separate source archive")
                response = self.client.get(f"/api/platform/product-releases/{release.pk}/download/")
                self.assertEqual(response.status_code, 200)
                response.close()
