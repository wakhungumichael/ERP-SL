import hashlib
import io
import json
import uuid
import zipfile
from datetime import timedelta
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient
from rest_framework.exceptions import ValidationError

from SL_Records import models as m, microsoft as ms
from SL_Records import tests as fixtures
from SL_Records.connectors import digest
from SL_Records.services import add_version


class ConnectorTests(TestCase):
    document = fixtures.RecordsTests.document
    upload = fixtures.RecordsTests.upload

    def setUp(self):
        fixtures.RecordsTests.setUp(self)
        mocked = patch("SL_Records.connectors.get_active_tenant_module_slugs", return_value={"records"})
        mocked.start()
        self.addCleanup(mocked.stop)

    def external(self, scopes):
        result = self.client.post("/api/records/integration-clients/", {"name": "Test system", "scopes": scopes}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        from Platform_Core.models import AuditEventLog
        evidence = AuditEventLog.objects.filter(event_type="records_exchange_key_issued").values("metadata")
        self.assertTrue(evidence.exists())
        self.assertNotIn(result.data["api_key"], json.dumps(list(evidence)))
        external = APIClient()
        external.credentials(HTTP_AUTHORIZATION="EDRMS " + result.data["api_key"])
        return external, result.data["id"]

    def station(self):
        result = self.client.post("/api/records/scanner-stations/", {"name": "Registry scanner"}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        agent = APIClient()
        agent.credentials(HTTP_AUTHORIZATION="Scanner " + result.data["station_key"])
        return agent, result.data["id"]

    def test_connection_lists_are_paged_filtered_sorted_and_scoped(self):
        self.station()
        _, client_id = self.external(["read"])
        for i in range(30):
            self.client.post("/api/records/scanner-stations/", {"name": f"Station {i:02}"}, format="json")
        m.ScannerStation.objects.create(tenant=self.foreign, name="Station foreign", token_hash="f" * 64)
        response = self.client.get("/api/records/scanner-stations/", {"page": 2, "page_size": 10, "q": "Station", "ordering": "-name"})
        self.assertEqual(response.data["count"], 30)
        self.assertEqual(len(response.data["results"]), 10)
        self.assertEqual(response.data["results"][0]["name"], "Station 19")
        self.assertEqual(self.client.get("/api/records/scanner-stations/", {"page":1, "ordering":"tenant__name"}).status_code,400)
        self.assertEqual(self.client.get("/api/records/scanner-stations/", {"page":1, "ordering":"--name"}).status_code,400)
        result = self.client.get("/api/records/integration-clients/", {"page": 1, "q": "Test", "ordering": "-name"})
        self.assertEqual([r["id"] for r in result.data["results"]], [client_id])
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/integration-clients/", {"page":1}).status_code,403)

    def test_scanner_registration_records_device_details_without_exposing_key(self):
        data = {"name": "Registry network scanner", "connection_type": "network", "adapter": "sane", "device": "airscan:e0:Registry"}
        result = self.client.post("/api/records/scanner-stations/", data, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        listing = self.client.get("/api/records/scanner-stations/")
        station = next(row for row in listing.data if row["id"] == result.data["id"])
        self.assertEqual(station["device"], data["device"])
        self.assertEqual(station["connection_type"], "network")
        self.assertNotIn(result.data["station_key"], json.dumps(listing.data))
        bad = self.client.post("/api/records/scanner-stations/", {"name": "Incomplete", "connection_type": "network"}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_external_capture_replay_different_body_and_scope(self):
        external, pk = self.external(["capture", "read"])
        def send(body=b"External document"):
            return external.post("/api/records/exchange/documents/", {"data": json.dumps({"title": "External test"}), "file": SimpleUploadedFile("test.txt", body)}, format="multipart", HTTP_IDEMPOTENCY_KEY="ref-100")
        created = send()
        self.assertEqual(created.status_code, 201, created.data)
        replay = send()
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(replay.data["id"], created.data["id"])
        self.assertEqual(send(b"Changed").status_code, 409)
        document = m.Document.objects.get(pk=created.data["id"])
        self.assertEqual(document.versions.count(), 1)
        self.assertEqual(external.get(f"/api/records/exchange/documents/{document.pk}/").status_code, 200)
        download = external.get(f"/api/records/exchange/documents/{document.pk}/versions/1/download/")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), b"External document")
        self.assertEqual(external.post(f"/api/records/exchange/documents/{document.pk}/archive/", {"reason": "Archive"}).status_code, 403)
        self.assertIn(self.client.delete(f"/api/records/integration-clients/{pk}/").status_code, [204])
        self.assertEqual(external.get("/api/records/exchange/documents/").status_code, 401)

    def test_external_visibility_key_isolation_and_selected_role(self):
        external, pk = self.external(["read"])
        other = self.document(tenant=self.foreign, owner=self.foreign_user, created_by=self.foreign_user)
        self.assertEqual(external.get(f"/api/records/exchange/documents/{other.pk}/").status_code, 404)
        self.assertIn(external.get("/api/records/documents/").status_code, [401, 403])
        self.assertEqual(external.post("/api/records/exchange/documents/", {"title": "Bad"}).status_code, 403)
        from Platform_Core.models import OrganizationMembership
        OrganizationMembership.objects.filter(user=self.owner, tenant=self.tenant).update(active_role_group_name=self.reader_role.name)
        self.owner.groups.add(self.reader_role)
        self.assertEqual(external.get("/api/records/exchange/documents/").status_code, 403)

    def test_external_archive_retains_bytes_and_hold(self):
        external, _ = self.external(["read", "archive"])
        document = self.document(record_status="record")
        # Upload must precede declaration.
        document.record_status = "draft"
        document.save()
        version = self.upload(document)
        document.record_status = "record"
        document.save()
        m.LegalHold.objects.create(document=document, placed_by=self.owner, reason="Preserve")
        result = external.post(f"/api/records/exchange/documents/{document.pk}/archive/", {"reason": "Archive official record"}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        document.refresh_from_db()
        self.assertEqual(document.record_status, "archived")
        self.assertTrue(document.legal_holds.filter(released_at__isnull=True).exists())
        self.assertTrue(version.file.storage.exists(version.file.name))
        self.assertTrue(document.events.filter(action="archive").exists())

    def test_scanner_claim_upload_retry_and_revocation(self):
        agent, station_id = self.station()
        profile = m.CaptureProfile.objects.create(tenant=self.tenant, code="test", name="English scan", max_pages=3)
        self.assertEqual(agent.post("/api/records/scanner-agent/", {}, format="json").data, {"job": None})
        created = self.client.post("/api/records/scan-jobs/", {"station": station_id, "profile": profile.pk, "pages": 1}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        job_id = created.data["id"]
        job = agent.post("/api/records/scanner-agent/", {}, format="json")
        self.assertEqual(job.data["job"]["id"], job_id)
        self.assertIsNone(agent.post("/api/records/scanner-agent/", {}, format="json").data["job"])
        image = io.BytesIO()
        Image.new("RGB", (20,20)).save(image, format="PNG")
        result = agent.post("/api/records/scanner-agent/", {"job": job_id, "file": SimpleUploadedFile("scan.png", image.getvalue())}, format="multipart")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["status"], "completed")
        retry = agent.post("/api/records/scanner-agent/", {"job": job_id}, format="json")
        self.assertEqual(retry.data["document"], result.data["document"])
        self.assertEqual(m.ScanReceipt.objects.count(), 1)
        self.assertIn(agent.get("/api/records/documents/").status_code, [401, 403])
        self.client.delete(f"/api/records/scanner-stations/{station_id}/")
        self.assertEqual(agent.post("/api/records/scanner-agent/", {}, format="json").status_code, 401)

    def test_scanner_offline_cross_tenant_changed_profile_and_role(self):
        agent, station_id = self.station()
        profile = m.CaptureProfile.objects.create(tenant=self.tenant, code="test", name="Test")
        payload = {"station": station_id, "profile": profile.pk, "pages": 1}
        self.assertEqual(self.client.post("/api/records/scan-jobs/", payload, format="json").status_code, 400)
        agent.post("/api/records/scanner-agent/", {}, format="json")
        created = self.client.post("/api/records/scan-jobs/", payload, format="json")
        agent.post("/api/records/scanner-agent/", {}, format="json")
        profile.ocr_language = "swa"
        profile.save()
        result = agent.post("/api/records/scanner-agent/", {"job": created.data["id"], "file": SimpleUploadedFile("scan.png", b"fake")}, format="multipart")
        self.assertEqual(result.status_code, 400, result.data)
        foreign = m.CaptureProfile.objects.create(tenant=self.foreign, code="foreign", name="Foreign")
        self.assertEqual(self.client.post("/api/records/scan-jobs/", {**payload, "profile": foreign.pk}, format="json").status_code, 404)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.post("/api/records/scanner-stations/", {"name": "Bad"}).status_code, 403)

    def test_cancelled_scan_never_creates_document_and_agent_can_continue(self):
        agent, station_id = self.station()
        agent.post("/api/records/scanner-agent/", {}, format="json")
        profile = m.CaptureProfile.objects.create(tenant=self.tenant, code="cancel", name="Cancellation test")
        created = self.client.post("/api/records/scan-jobs/", {"station": station_id, "profile": profile.pk}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        pk = created.data["id"]
        agent.post("/api/records/scanner-agent/", {}, format="json")
        self.assertEqual(self.client.delete(f"/api/records/scan-jobs/{pk}/").data["status"], "cancelled")
        result = agent.post("/api/records/scanner-agent/", {"job": pk, "file": SimpleUploadedFile("cancelled.png", b"cancelled")}, format="multipart")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["status"], "cancelled")
        self.assertIsNone(result.data["document"])
        self.assertEqual(m.Document.objects.count(), 0)
        self.assertIsNone(agent.post("/api/records/scanner-agent/", {}, format="json").data["job"])

    def test_private_preview_text_email_tiff_docx_and_invalid_office(self):
        from SL_Records.preview import email_text
        html = email_text(b'Subject: HTML letter\nContent-Type: text/html\n\n<head><style>hidden</style></head><body><p>Readable letter</p><script>alert(1)</script><img src="https://example.test/tracker"></body>')
        self.assertIn("Readable letter", html)
        self.assertNotIn("alert(1)", html)
        self.assertNotIn("tracker", html)
        for name, body, kind in [("readme.txt", b"Readable text", "text"), ("letter.eml", b"Subject: Letter\nFrom: sender@example.test\nContent-Type: text/plain\n\nEmail content", "text")]:
            doc = self.document()
            add_version(doc, SimpleUploadedFile(name, body), self.owner, reason="Capture")
            result = self.client.get(f"/api/records/documents/{doc.pk}/versions/1/preview/")
            self.assertEqual(result.status_code, 200, result.data if hasattr(result, "data") else result.content)
            self.assertEqual(result["X-Records-Preview-Kind"], kind)
            self.assertEqual(result["Cache-Control"], "private, no-store")
        data = io.BytesIO()
        Image.new("RGB", (10,10)).save(data, format="TIFF", save_all=True, append_images=[Image.new("RGB", (10,10), "red")])
        doc = self.document()
        add_version(doc, SimpleUploadedFile("scan.tiff", data.getvalue()), self.owner, reason="Capture")
        result = self.client.get(f"/api/records/documents/{doc.pk}/versions/1/preview/")
        self.assertEqual(result["X-Records-Preview-Kind"], "pdf")
        self.assertTrue(result.content.startswith(b"%PDF"))
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Contract paragraph</w:t></w:r></w:p></w:document>')
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", data.getvalue()), self.owner, reason="Capture")
        with patch("SL_Records.preview.shutil.which", return_value=None):
            result = self.client.get(f"/api/records/documents/{doc.pk}/versions/1/preview/")
            self.assertIn(b"Contract paragraph", result.content)
            bad = self.document()
            add_version(bad, SimpleUploadedFile("bad.docx", b"bad zip"), self.owner, reason="Capture")
            self.assertEqual(self.client.get(f"/api/records/documents/{bad.pk}/versions/1/preview/").status_code, 400)

    def test_preview_integrity_quarantine_disposition_and_tenant(self):
        doc = self.document()
        version = self.upload(doc)
        url = f"/api/records/documents/{doc.pk}/versions/1/preview/"
        doc.record_status = "disposed"
        doc.save()
        self.assertEqual(self.client.get(url).status_code, 400)
        doc.record_status = "draft"
        doc.save()
        version.inspection = {"malware": "infected"}
        version.save()
        self.assertEqual(self.client.get(url).status_code, 400)
        version.inspection = {}
        version.sha256 = "0" * 64
        version.save()
        self.assertEqual(self.client.get(url).status_code, 400)
        self.client.force_authenticate(self.foreign_user)
        self.assertIn(self.client.get(url).status_code, [403, 404])


@override_settings(RECORDS_CONNECTOR_KEY=Fernet.generate_key().decode(), RECORDS_MICROSOFT_SECRETS={"records-test": "test-only"})
class MicrosoftTests(TestCase):
    def setUp(self):
        ConnectorTests.setUp(self)
        # Legacy provider-flow fixtures use opaque bytes, not DOCX packages.
        # The actual tracked-DOCX preparation has its own real-package tests.
        m.OfficeEditingPolicy.objects.create(tenant=self.tenant, auto_track_changes=False)
    document = fixtures.RecordsTests.document
    upload = fixtures.RecordsTests.upload
    def config(self):
        return m.MicrosoftConnection.objects.create(tenant=self.tenant, directory_id=uuid.uuid4(), client_id=uuid.uuid4(), outlook_enabled=True, office_enabled=True)

    @patch("SL_Records.microsoft.graph")
    def test_office_health_checks_real_delegated_drive_response(self, graph):
        self.config()
        graph.return_value = {"id": "drive-1", "driveType": "business"}
        result = self.client.get("/api/records/microsoft/office-health/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["status"], "reachable")
        self.assertIn("licence", result.data["note"])
        graph.return_value = {}
        self.assertEqual(self.client.get("/api/records/microsoft/office-health/").status_code, 400)
        graph.side_effect = ValidationError("Microsoft unavailable")
        self.assertEqual(self.client.get("/api/records/microsoft/office-health/").status_code, 400)

    @patch("SL_Records.microsoft.graph")
    def test_office_legal_hold_blocks_start_and_commit_but_allows_cancel(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"base-file"), self.owner, reason="Capture")
        hold = m.LegalHold.objects.create(document=doc, reason="Preserve", placed_by=self.owner)
        url = f"/api/records/documents/{doc.pk}/office/"
        self.assertEqual(self.client.post(url, {"consent": True}, format="json").status_code, 400)
        graph.assert_not_called()
        hold.released_at = timezone.now()
        hold.save(update_fields=["released_at"])
        graph.return_value = {"id": "held-copy", "webUrl": "https://example.sharepoint.com/file.docx"}
        result = self.client.post(url, {"consent": True}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        session_id = result.data["id"]
        m.LegalHold.objects.create(document=doc, reason="Preserve again", placed_by=self.owner)
        graph.reset_mock()
        result = self.client.post(f"/api/records/office-sessions/{session_id}/save/", {"reason": "Edit"}, format="json")
        self.assertEqual(result.status_code, 400)
        graph.assert_not_called()
        self.assertEqual(doc.versions.count(), 1)
        graph.return_value = {}
        self.assertEqual(self.client.post(f"/api/records/office-sessions/{session_id}/cancel/", {}, format="json").status_code, 200)
        doc.refresh_from_db()
        self.assertIsNone(doc.checked_out_by)

    @patch("SL_Records.microsoft.graph")
    def test_interrupted_preparation_requires_wait_and_reports_unknown_remote_copy(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"base-file"), self.owner, reason="Capture")
        graph.return_value = {"id": "known-copy", "webUrl": "https://example.sharepoint.com/file.docx"}
        created = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        session = m.OfficeEditSession.objects.get(pk=created.data["id"])
        session.status = "preparing"
        session.item_id = ""
        session.save(update_fields=["status", "item_id"])
        url = f"/api/records/office-sessions/{session.pk}/recover-preparation/"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)
        m.OfficeEditSession.objects.filter(pk=session.pk).update(created_at=timezone.now() - timedelta(minutes=11))
        result = self.client.post(url, {}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["status"], "recovery_pending")
        doc.refresh_from_db()
        self.assertIsNone(doc.checked_out_by)
        self.assertEqual(doc.versions.count(), 1)

    @patch("SL_Records.microsoft.graph")
    def test_failed_upload_does_not_claim_unknown_remote_copy_was_deleted(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"base-file"), self.owner, reason="Capture")
        graph.side_effect = ValidationError("Connection interrupted")
        response = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(m.OfficeEditSession.objects.get(document=doc).status, "recovery_pending")
        doc.refresh_from_db()
        self.assertIsNone(doc.checked_out_by)

    @patch("SL_Records.microsoft.graph")
    def test_session_access_and_review_protection_are_rechecked(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"base-file"), self.owner, reason="Capture")
        graph.return_value = {"id": "review-copy", "webUrl": "https://example.sharepoint.com/file.docx"}
        created = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        session_id = created.data["id"]
        self.client.force_authenticate(self.reader)
        self.assertIn(self.client.get(f"/api/records/documents/{doc.pk}/office/").status_code, (403, 404))
        self.assertIn(self.client.post(f"/api/records/office-sessions/{session_id}/save/", {"reason": "Edit"}, format="json").status_code, (403, 404))
        self.client.force_authenticate(self.owner)
        m.Document.objects.filter(pk=doc.pk).update(workflow_status="in_progress")
        graph.reset_mock()
        self.assertEqual(self.client.post(f"/api/records/office-sessions/{session_id}/save/", {"reason": "Edit"}, format="json").status_code, 400)
        graph.assert_not_called()
        self.assertEqual(doc.versions.count(), 1)

    @patch("SL_Records.microsoft.graph")
    def test_delayed_upload_after_recovery_preserves_id_for_cleanup_retry(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"base-file"), self.owner, reason="Capture")
        def delayed(identity, path, method="GET", body=None, **kwargs):
            if method == "PUT":
                m.OfficeEditSession.objects.filter(document=doc).update(status="recovery_pending")
                return {"id": "late-copy", "webUrl": "https://example.sharepoint.com/file.docx"}
            raise ValidationError("Cleanup unavailable")
        graph.side_effect = delayed
        result = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        self.assertEqual(result.status_code, 400)
        session = m.OfficeEditSession.objects.get(document=doc)
        self.assertEqual(session.status, "cleanup_pending")
        self.assertEqual(session.item_id, "late-copy")
        doc.refresh_from_db()
        self.assertIsNone(doc.checked_out_by)

    def test_encrypted_credentials_and_missing_operator_setup(self):
        sealed = ms.seal({"refresh_token": "private-test-value"})
        self.assertNotIn("private-test-value", sealed)
        self.assertEqual(ms.unseal(sealed)["refresh_token"], "private-test-value")
        with override_settings(RECORDS_CONNECTOR_KEY=""):
            with self.assertRaises(ValidationError):
                ms.seal("test")
        self.client.force_authenticate(self.reader)
        result = self.client.post("/api/records/microsoft/settings/", {"client_id": str(uuid.uuid4()), "directory_id": str(uuid.uuid4()), "outlook_enabled": True, "office_enabled": True}, format="json")
        self.assertEqual(result.status_code, 403)

    @patch("SL_Records.microsoft.application")
    def test_oauth_form_callback_is_one_time_and_bound_to_user(self, application):
        config = self.config()
        app, cache = MagicMock(), MagicMock()
        app.initiate_auth_code_flow.return_value = {"state": "test-state", "auth_uri": "https://login.microsoftonline.com/test"}
        app.acquire_token_by_auth_code_flow.return_value = {"access_token": "not-returned-to-browser"}
        cache.serialize.return_value = "{}"
        application.return_value = app, cache
        result = self.client.post("/api/records/microsoft/connect/", {}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        identity = m.MicrosoftIdentity.objects.get(tenant=self.tenant, user=self.owner)
        self.assertNotIn("test-state", identity.encrypted_flow)
        callback = APIClient()
        result = callback.post("/api/records/microsoft/callback/", {"state": "test-state", "code": "one-time-code"})
        self.assertEqual(result.status_code, 302)
        self.assertNotIn("one-time-code", result.url)
        identity.refresh_from_db()
        self.assertTrue(identity.encrypted_cache)
        self.assertIsNone(identity.flow_state_hash)
        callback.post("/api/records/microsoft/callback/", {"state": "test-state", "code": "one-time-code"})
        self.assertEqual(app.acquire_token_by_auth_code_flow.call_count, 1)
        self.assertEqual(m.MicrosoftIdentity.objects.filter(user=self.reader).count(), 0)

    @patch("SL_Records.microsoft.graph")
    def test_outlook_import_preserves_mime_and_is_idempotent(self, graph):
        self.config()
        mime = b"Subject: Incoming test\nContent-Type: text/plain\n\nOriginal MIME bytes"
        graph.side_effect = [{"subject": "Incoming test", "from": None}, mime]
        result = self.client.post("/api/records/microsoft/messages/", {"message_id": "message-1"}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        doc = m.Document.objects.get(pk=result.data["id"])
        self.assertEqual(doc.record_status, "draft")
        self.assertEqual(doc.confidentiality, "confidential")
        self.assertEqual(doc.branch, self.branch)
        self.assertEqual(doc.registry.direction, "incoming")
        self.assertEqual(doc.versions.first().sha256, hashlib.sha256(mime).hexdigest())
        from SL_Records.indexing import extract_version
        self.assertEqual(extract_version(doc.versions.first()), "complete")
        self.assertIn("Original MIME bytes", doc.versions.first().extracted_text)
        replay = self.client.post("/api/records/microsoft/messages/", {"message_id": "message-1"}, format="json")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(graph.call_count, 2)

    @patch("SL_Records.microsoft.graph")
    def test_office_new_version_and_unchanged_cleanup(self, graph):
        self.config()
        doc = self.document()
        version = add_version(doc, SimpleUploadedFile("contract.docx", b"original-test-file"), self.owner, reason="Capture")
        graph.return_value = {"id": "working-copy-1", "webUrl": "https://example.sharepoint.com/contract.docx"}
        result = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        session = m.OfficeEditSession.objects.get(pk=result.data["id"])
        doc.refresh_from_db()
        self.assertEqual(doc.checked_out_by, self.owner)
        graph.side_effect = [b"edited-test-file", {}]
        saved = self.client.post(f"/api/records/office-sessions/{session.pk}/save/", {"reason": "Amend clause"}, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        doc.refresh_from_db()
        self.assertEqual(doc.current_version, 2)
        self.assertEqual(doc.versions.get(number=2).extraction_status, "pending")
        self.assertTrue(doc.events.filter(action="checkout").exists())
        self.assertTrue(doc.events.filter(action="version_added").exists())
        self.assertIsNone(doc.checked_out_by)
        self.assertEqual(doc.versions.get(number=1).sha256, version.sha256)
        self.assertEqual(saved.data["status"], "closed")
        self.assertEqual(self.client.post(f"/api/records/office-sessions/{session.pk}/save/", {"reason": "Replay"}, format="json").status_code, 200)
        self.assertEqual(doc.versions.count(), 2)

    @patch("SL_Records.microsoft.graph")
    def test_office_conflict_protected_records_and_cancel(self, graph):
        self.config()
        doc = self.document()
        add_version(doc, SimpleUploadedFile("contract.docx", b"contract-base"), self.owner, reason="Capture")
        graph.return_value = {"id": "copy-2", "webUrl": "https://example.sharepoint.com/copy.docx"}
        created = self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json")
        pk = created.data["id"]
        m.Document.objects.filter(pk=doc.pk).update(revision=999)
        graph.return_value = b"modified-file"
        result = self.client.post(f"/api/records/office-sessions/{pk}/save/", {"reason": "Change"}, format="json")
        self.assertEqual(result.status_code, 400, result.data)
        self.assertEqual(m.OfficeEditSession.objects.get(pk=pk).status, "ready")
        self.assertEqual(doc.versions.count(), 1)
        graph.return_value = {}
        self.assertEqual(self.client.post(f"/api/records/office-sessions/{pk}/cancel/", {}, format="json").status_code, 200)
        doc.refresh_from_db()
        self.assertIsNone(doc.checked_out_by)
        doc.record_status = "record"
        doc.save()
        self.assertEqual(self.client.post(f"/api/records/documents/{doc.pk}/office/", {"consent": True}, format="json").status_code, 400)

    @patch("SL_Records.microsoft.token", return_value="test-bearer")
    @patch("SL_Records.microsoft.requests.get")
    @patch("SL_Records.microsoft.requests.request")
    def test_download_redirect_does_not_forward_graph_token(self, request, get, token):
        first = MagicMock(status_code=302, headers={"Location": "https://example.sharepoint.com/download?ticket=test"})
        second = MagicMock(status_code=200)
        second.iter_content.return_value = [b"office-bytes"]
        request.return_value, get.return_value = first, second
        self.assertEqual(ms.graph(MagicMock(), "/me/drive/items/id/content", binary=True, download=True), b"office-bytes")
        self.assertNotIn("headers", get.call_args.kwargs)
        first.headers["Location"] = "http://127.0.0.1/internal"
        with self.assertRaises(ValidationError):
            ms.graph(MagicMock(), "/me/drive/items/id/content", binary=True, download=True)
        request.return_value = MagicMock(status_code=404)
        self.assertEqual(ms.graph(MagicMock(), "/me/drive/items/id", "DELETE"), {})
