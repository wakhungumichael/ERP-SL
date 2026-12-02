"""Run against both the full ERP and standalone EDRMS migration families."""
import json
import os
import tempfile
import uuid
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import FileSystemStorage
from django.db.migrations.recorder import MigrationRecorder
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from Platform_Core.apps import guard_product_database
from Platform_Core.models import OrganizationMembership, Tenant, TenantBranch
from SL_Records import models as m


@override_settings(SL_DEPLOYMENT_ID="11111111-1111-4111-8111-111111111111", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ProductDistributionTests(TestCase):
    def setUp(self):
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        setting = override_settings(RECORDS_STORAGE_ROOT=Path(self.files.name) / "records", MEDIA_ROOT=Path(self.files.name) / "media")
        setting.enable(); self.addCleanup(setting.disable)
        storage = patch.object(m.DocumentVersion._meta.get_field("file"), "storage", FileSystemStorage(location=Path(self.files.name) / "records"))
        storage.start(); self.addCleanup(storage.stop)
        with patch.dict(os.environ, {"SL_BOOTSTRAP_PASSWORD": "Product acceptance 2026! unique"}):
            call_command("bootstrap_product", organization_code="product-test", organization_name="Product test",
                admin_username="product.admin", admin_email="product@example.test", noinput=True, stdout=StringIO())
        self.user = get_user_model().objects.get(username="product.admin")
        self.tenant = Tenant.objects.get(code="product-test")
        self.client = APIClient(); self.client.force_authenticate(self.user)

    def key(self, scopes):
        response = self.client.post("/api/records/integration-clients/", {"name": "Separate product", "scopes": scopes}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        client = APIClient(); client.credentials(HTTP_AUTHORIZATION="EDRMS " + response.data["api_key"])
        return client, response.data["id"]

    def capture(self, client, key="source-operation-1", body=b"Product document"):
        return client.post("/api/records/exchange/v1/documents/", {"data": json.dumps({"title": "Interoperable record"}),
            "file": SimpleUploadedFile("record.txt", body)}, format="multipart", HTTP_IDEMPOTENCY_KEY=key)

    def test_bootstrap_login_workflow_and_optional_choices(self):
        self.assertTrue(TenantBranch.objects.filter(tenant=self.tenant).exists())
        response = self.client.get("/api/platform/auth/me/")
        self.assertEqual(response.status_code, 200)
        response = self.client.get("/api/platform/workflows/inbox/")
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.assertEqual(self.client.get("/api/records/choices/user/").status_code, 200)
        with patch.dict(os.environ, {"SL_BOOTSTRAP_PASSWORD": "Product acceptance 2026! unique"}):
            with self.assertRaises(CommandError):
                call_command("bootstrap_product", organization_code="product-test", organization_name="Overwrite",
                    admin_username="different", admin_email="other@example.test", noinput=True, stdout=StringIO())

    def test_uuid_contract_capture_retry_and_integrity_checked_download(self):
        client, _ = self.key(["read", "capture"])
        capability = client.get("/api/records/exchange/v1/capabilities/")
        self.assertEqual(capability.status_code, 200, capability.data)
        self.assertEqual(capability.data["api_version"], "1")
        created = self.capture(client)
        self.assertEqual(created.status_code, 201, created.data)
        uid = str(uuid.UUID(created.data["document_uid"]))
        replay = self.capture(client)
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(replay.data["document_uid"], uid)
        self.assertEqual(self.capture(client, body=b"Different").status_code, 409)
        detail = client.get(f"/api/records/exchange/v1/documents/{uid}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data["instance_id"], settings.SL_DEPLOYMENT_ID)
        download = client.get(f"/api/records/exchange/v1/documents/{uid}/versions/1/download/")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), b"Product document")
        listing = client.get("/api/records/exchange/v1/documents/")
        self.assertEqual(listing.status_code, 200, listing.data)
        self.assertEqual(listing.data["results"][0]["document_uid"], uid)

    def test_references_are_idempotent_scoped_and_do_not_grant_access(self):
        client, key_id = self.key(["read", "capture", "link"])
        created = self.capture(client)
        self.assertEqual(created.status_code, 201, created.data)
        uid = created.data["document_uid"]
        path = f"/api/records/exchange/v1/documents/{uid}/references/"
        reference = {"source_instance": "22222222-2222-4222-8222-222222222222", "source_module": "procurement", "entity_type": "purchase-order", "entity_id": "PO-0042"}
        first = client.post(path, reference, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        replay = client.post(path, reference, format="json")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(first.data["reference_uid"], replay.data["reference_uid"])
        self.assertEqual(m.ExternalDocumentReference.objects.count(), 1)
        read_only, _ = self.key(["read"])
        self.assertEqual(read_only.post(path, reference, format="json").status_code, 403)
        foreign = Tenant.objects.create(code="foreign-product", name="Foreign product")
        outsider = get_user_model().objects.create_user("foreign.integration")
        document = m.Document.objects.create(tenant=foreign, reference="FOREIGN-1", title="Foreign", owner=outsider, created_by=outsider)
        identity = m.DocumentIdentity.objects.create(document=document)
        self.assertEqual(client.get(f"/api/records/exchange/v1/documents/{identity.uid}/").status_code, 404)
        self.assertEqual(client.post(f"/api/records/exchange/v1/documents/{identity.uid}/references/", reference, format="json").status_code, 404)
        m.LegalHold.objects.create(document_id=created.data["id"], reason="Hold", placed_by=self.user)
        self.assertEqual(client.post(path, {**reference, "entity_id": "PO-0043"}, format="json").status_code, 400)
        m.IntegrationClient.objects.filter(pk=key_id).update(is_active=False)
        self.assertEqual(client.get(path).status_code, 401)

    @override_settings(SL_DEPLOYMENT_ID="")
    def test_missing_deployment_identity_fails_closed(self):
        client, _ = self.key(["read"])
        self.assertEqual(client.get("/api/records/exchange/v1/capabilities/").status_code, 503)

    def test_standalone_boundaries(self):
        if settings.SL_PRODUCT_PROFILE != "edrms":
            self.skipTest("Standalone-only source boundary")
        self.assertFalse(apps.is_installed("SL_Projects"))
        self.assertFalse(apps.is_installed("SL_Weighbridge"))
        self.assertFalse(apps.is_installed("SL_Ticketing"))
        for path in ["/api/projects/", "/api/sales/", "/api/payments/", "/api/commercial-weighbridge/"]:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/api/records/choices/project/").status_code, 400)
        self.assertEqual({value["task"].split(".")[0] for value in settings.CELERY_BEAT_SCHEDULE.values()}, {"Platform_Core", "SL_Records"})
        self.assertEqual({value["task"] for value in settings.CELERY_BEAT_SCHEDULE.values() if value["task"].startswith("Platform_Core.")}, {"Platform_Core.tasks.refresh_product_license", "Platform_Core.tasks.check_product_updates"})
        MigrationRecorder(connection).record_applied("SL_Weighbridge", "0001_initial")
        with self.assertRaises(CommandError):
            guard_product_database(None, "default")
