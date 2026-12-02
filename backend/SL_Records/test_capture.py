import io
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.exceptions import PermissionDenied, ValidationError

from SL_Records import tests as fixtures
from SL_Records.models import CaptureProfile, ScanReceipt, Document, DataClass
from SL_Records.capture import import_scan_folder, capture_health
from SL_Records.indexing import extract_version


class CaptureTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document
    upload = fixtures.RecordsTests.upload

    def profile(self, **values):
        return CaptureProfile.objects.create(tenant=self.tenant, code="desk", name="Registry desk", **values)

    def scan_file(self, name="letter.png", color="white"):
        body = io.BytesIO()
        Image.new("RGB", (100, 100), color).save(body, format="PNG")
        return SimpleUploadedFile(name, body.getvalue(), content_type="image/png")

    def test_profile_defaults_and_ocr_snapshot_survive_profile_edits(self):
        template = DataClass.objects.create(tenant=self.tenant, code="scan", name="Scanned correspondence")
        profile = self.profile(data_class=template, confidentiality="restricted", direction="incoming", ocr_language="eng+swa", max_pages=12)
        result = self.client.post("/api/records/documents/", {"data": json.dumps({"title": "Incoming scan", "capture_profile": profile.pk})}, format="multipart")
        self.assertEqual(result.status_code, 201, result.data)
        document = Document.objects.get(pk=result.data["id"])
        self.assertEqual(document.confidentiality, "restricted")
        self.assertEqual(document.data_class, template)
        self.assertEqual(document.registry.direction, "incoming")
        profile.ocr_language = "eng"
        profile.max_pages = 2
        profile.save()
        self.upload(document)
        version = document.versions.first()
        self.assertEqual(version.capture_settings["ocr_language"], "eng+swa")
        self.assertEqual(version.capture_settings["max_pages"], 12)
        forged = self.client.patch(f"/api/records/documents/{document.pk}/", {"revision": document.revision, "reason": "Edit", "capture_settings": {"ocr_language": "bad"}}, format="json")
        self.assertEqual(forged.status_code, 200, forged.data)
        document.refresh_from_db()
        self.assertEqual(document.capture_settings["ocr_language"], "eng+swa")

    def test_profile_boundaries_and_language_validation(self):
        foreign = CaptureProfile.objects.create(tenant=self.foreign, code="foreign", name="Foreign")
        response = self.client.post("/api/records/documents/", {"title": "Wrong profile", "capture_profile": foreign.pk}, format="json")
        self.assertEqual(response.status_code, 400)
        for values in [{"ocr_language": "eng --bad"}, {"max_pages": 51}, {"folder_alias": "arbitrary"}]:
            response = self.client.post("/api/records/configuration/capture-profiles/", {"code": "desk", "name": "Desk", **values}, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/capture-health/").status_code, 403)
        self.assertEqual(self.client.post("/api/records/configuration/capture-profiles/", {"code": "desk", "name": "Desk"}, format="json").status_code, 403)

    @patch("SL_Records.capture.get_active_tenant_module_slugs", return_value={"records"})
    def test_private_folder_dry_run_retry_originals_and_progress(self, modules):
        root = Path(self.files.name) / "scan-inbox"
        root.mkdir()
        profile = self.profile(folder_alias="frontdesk", department="Registry", ocr_language="eng+swa")
        for number in range(3):
            path = root / f"scan-{number}.png"
            path.write_bytes(self.scan_file(color=["red", "green", "blue"][number]).read())
            os.utime(path, (time.time() - 60, time.time() - 60))
        config = {"frontdesk": {"tenant": self.tenant.code, "path": str(root), "enabled": True}}
        with override_settings(RECORDS_SCAN_SOURCES=config):
            self.assertEqual(import_scan_folder(profile, self.owner, limit=1)["candidates"], 1)
            self.assertEqual(Document.objects.count(), 0)
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True, limit=1)["captured"], 1)
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True, limit=1)["captured"], 1)
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True, limit=1)["captured"], 1)
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True)["already_imported"], 3)
        self.assertEqual(len(list(root.iterdir())), 3)
        self.assertEqual(ScanReceipt.objects.count(), 3)
        for d in Document.objects.all():
            self.assertEqual(d.record_status, "draft")
            self.assertEqual(d.branch_id, self.branch.pk)
            self.assertEqual(d.versions.first().capture_settings["ocr_language"], "eng+swa")

    @patch("SL_Records.capture.get_active_tenant_module_slugs", return_value={"records"})
    def test_folder_tenant_public_media_settling_and_role_restrictions(self, modules):
        root = Path(self.files.name) / "scan-inbox"
        root.mkdir()
        (root / "writing.png").write_bytes(self.scan_file().read())
        profile = self.profile(folder_alias="frontdesk")
        source = {"tenant": self.tenant.code, "path": str(root), "enabled": True}
        with override_settings(RECORDS_SCAN_SOURCES={"frontdesk": source}):
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True)["not_ready"], 1)
            with self.assertRaises(PermissionDenied):
                import_scan_folder(profile, self.reader, apply=True)
            with self.assertRaises(PermissionDenied):
                import_scan_folder(profile, self.foreign_user, apply=True)
        with override_settings(RECORDS_SCAN_SOURCES={"frontdesk": {**source, "tenant": self.foreign.code}}):
            with self.assertRaises(ValidationError):
                import_scan_folder(profile, self.owner, apply=True)
        with override_settings(MEDIA_ROOT=root, RECORDS_SCAN_SOURCES={"frontdesk": source}):
            with self.assertRaises(ValidationError):
                import_scan_folder(profile, self.owner, apply=True)
        with override_settings(RECORDS_SCAN_SOURCES={"frontdesk": source}), patch("pathlib.Path.is_symlink", return_value=True):
            self.assertEqual(import_scan_folder(profile, self.owner, apply=True, settle_seconds=0)["rejected"], 1)
        self.assertFalse(Document.objects.exists())

    def test_runtime_health_does_not_expose_paths_and_checks_languages(self):
        with patch("SL_Records.capture.shutil.which", return_value="C:/private/tool.exe"), patch("SL_Records.capture.subprocess.run", return_value=SimpleNamespace(stdout=b"List of available languages in secret-folder:\neng\nswa\n")):
            report = capture_health(self.tenant)
        self.assertEqual(report["languages"], ["eng", "swa"])
        self.assertEqual(report["ocr_engine"], "ready")
        self.assertNotIn("private", str(report))
        self.assertNotIn("secret-folder", str(report))
        self.assertEqual(report["adapters"]["windows_wia"], "local_station_helper")
        self.assertEqual(report["adapters"]["twain_only"], "external_capture_software_required")

    def test_multipage_tiff_uses_frozen_language_and_page_limit(self):
        stream = io.BytesIO()
        images = [Image.new("RGB", (100, 100), color) for color in ["white", "red", "blue"]]
        images[0].save(stream, format="TIFF", save_all=True, append_images=images[1:])
        document = self.document(capture_settings={"ocr_language": "eng+swa", "max_pages": 2, "ocr_enabled": True})
        from SL_Records.services import add_version
        version = add_version(document, SimpleUploadedFile("scan.tiff", stream.getvalue()), self.owner, reason="Scan")
        with patch("pytesseract.image_to_string", side_effect=["First page", "Second page"]) as ocr:
            self.assertEqual(extract_version(version), "partial")
        self.assertEqual(ocr.call_count, 2)
        self.assertEqual(ocr.call_args.kwargs["lang"], "eng+swa")
        version.refresh_from_db()
        self.assertIn("Second page", version.extracted_text)

    def test_disabled_ocr_keeps_file_and_marks_content_unavailable(self):
        document = self.document(capture_settings={"ocr_enabled": False})
        from SL_Records.services import add_version
        version = add_version(document, self.scan_file(), self.owner, reason="No OCR")
        with patch("pytesseract.image_to_string") as ocr:
            self.assertEqual(extract_version(version), "ocr_disabled")
            ocr.assert_not_called()
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/versions/1/download/").status_code, 200)
