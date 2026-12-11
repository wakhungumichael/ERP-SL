from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from SL_Records.models import DataClass, Descriptor, MetadataField, RegistryEntry, LegalHold, RetentionSchedule
from SL_Records import tests as fixtures


class RecordsExperienceTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document
    upload = fixtures.RecordsTests.upload
    action = fixtures.RecordsTests.action
    workflow = fixtures.RecordsTests.workflow

    def test_readiness_and_registration_collect_all_required_fields_and_file(self):
        category = DataClass.objects.create(tenant=self.tenant, code="contract", name="Contract", standard_requirements={"sender": True})
        field = Descriptor.objects.create(tenant=self.tenant, code="contract_number", name="Contract number")
        MetadataField.objects.create(tenant=self.tenant, data_class=category, descriptor=field, required=True)
        document = self.document(data_class=category)
        response = self.client.get(f"/api/records/documents/{document.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(set(response.data["readiness"]["registration"]), {"sender", "metadata.contract_number", "file"})
        registered = self.action(document, "register")
        self.assertEqual(registered.status_code, 400)
        self.assertEqual(set(registered.data), {"sender", "metadata", "file"})

    def test_document_choices_are_searchable_paginated_and_permission_scoped(self):
        hidden = self.document(owner=self.reader, confidentiality="restricted", title="Secret contract")
        for i in range(24):
            self.document(title=f"Public contract {i}")
        response = self.client.get("/api/records/choices/document/", {"q": "contract"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 24)
        self.assertEqual(len(response.data["results"]), 20)
        self.assertIsNotNone(response.data["next"])
        selected = self.client.get("/api/records/choices/document/", {"selected": hidden.pk})
        self.assertIsNone(selected.data["selected"])
        self.assertEqual(self.client.get("/api/records/choices/document/", {"page": 2}).data["count"], 24)
        self.assertEqual(self.client.get("/api/records/choices/document/", {"exclude": "x"}).status_code, 400)

    def test_user_choices_exclude_other_organizations(self):
        response = self.client.get("/api/records/choices/user/")
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(self.owner.pk, ids)
        self.assertNotIn(self.foreign_user.pk, ids)

    def test_personal_registry_and_date_filters_apply_to_counts_and_exports(self):
        document = self.document(received_date=timezone.localdate())
        RegistryEntry.objects.create(document=document, direction="incoming", assigned_to=self.owner)
        other = self.document()
        RegistryEntry.objects.create(document=other, direction="incoming", assigned_to=self.reader)
        filters = {"assigned_to_me": "true", "date_basis": "received_date", "date_from": str(timezone.localdate())}
        response = self.client.get("/api/records/documents/", filters)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["registry"]["assigned_to_name"], self.owner.username)
        exported = self.client.get("/api/records/reports/registry/", {**filters, "download": "csv"})
        self.assertIn(document.reference, exported.content.decode())
        self.assertNotIn(other.reference, exported.content.decode())

    def test_disposition_readiness_explains_holds_expiry_and_requester(self):
        schedule = RetentionSchedule.objects.create(tenant=self.tenant, name="Disposal", retention_days=1, final_action="dispose")
        document = self.document(record_status="record", retention_schedule=schedule, retention_due=timezone.localdate() - timedelta(days=1))
        LegalHold.objects.create(document=document, reason="Litigation", placed_by=self.owner)
        response = self.client.get(f"/api/records/documents/{document.pk}/")
        self.assertTrue(any("hold" in message for message in response.data["readiness"]["disposition"]))
        document.legal_holds.update(released_at=timezone.now())
        self.assertEqual(self.action(document, "request-disposition").status_code, 200)
        response = self.client.get(f"/api/records/documents/{document.pk}/")
        self.assertTrue(any("different" in message for message in response.data["readiness"]["disposition"]))

    def test_retry_extraction_requires_edit_access_and_rejects_disposed_files(self):
        document = self.document()
        version = self.upload(document)
        version.extraction_status = "failed"
        version.save()
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.action(document, "retry-extraction").status_code, 403)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.action(document, "retry-extraction").status_code, 200)
        version.refresh_from_db()
        self.assertEqual(version.extraction_status, "pending")
        document.record_status = "disposed"
        document.save()
        self.assertEqual(self.action(document, "retry-extraction").status_code, 400)

    def test_retry_file_checks_targets_only_the_requested_version(self):
        document = self.document()
        first = self.upload(document)
        second = self.upload(document, b"Revised content for the second version")
        document.versions.update(extraction_status="failed")
        url = f"/api/records/documents/{document.pk}/actions/retry-extraction/"
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.post(url, {"reason": "Recheck", "version": first.number}, format="json").status_code, 403)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post(url, {"reason": "Recheck", "version": first.number}, format="json").status_code, 200)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.extraction_status, "pending")
        self.assertEqual(second.extraction_status, "failed")
        self.assertEqual(self.client.post(url, {"reason": "Recheck", "version": 999}, format="json").status_code, 404)
        self.assertEqual(self.client.post(url, {"reason": "Recheck", "version": 0}, format="json").status_code, 400)

    def test_version_comparison_is_scoped_and_blocks_disposed_records(self):
        document = self.document(confidentiality="restricted")
        self.upload(document, b"Old contract clause")
        self.upload(document, b"Revised contract clause")
        url = f"/api/records/documents/{document.pk}/compare/?before=1&after=2"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("-Old contract clause", response.data["diff"])
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_authenticate(self.owner)
        document.record_status = "disposed"
        document.save()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_unindexed_word_versions_highlight_words_and_preserve_audit_references(self):
        from io import BytesIO
        import zipfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from SL_Records.services import add_version
        from Platform_Core.models import AuditEventLog
        document = self.document()
        versions = []
        for text in ["Delivery within ten days", "Delivery within five days"]:
            stream = BytesIO()
            with zipfile.ZipFile(stream, "w") as package:
                package.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>' + text + '</w:t></w:r></w:p></w:body></w:document>')
            versions.append(add_version(document, SimpleUploadedFile("terms.docx", stream.getvalue()), self.owner, reason="Revise delivery"))
        self.assertTrue(all(version.extraction_status == "pending" for version in versions))
        response = self.client.get(f"/api/records/documents/{document.pk}/compare/?before=1&after=2")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["text_available"])
        self.assertFalse(response.data["truncated"])
        segments = response.data["changes"][0]["segments"]
        self.assertEqual([part["text"] for part in segments["before"] if part["changed"]], ["ten"])
        self.assertEqual([part["text"] for part in segments["after"] if part["changed"]], ["five"])
        self.assertEqual("".join(part["text"] for part in segments["after"]), "Delivery within five days")
        self.assertEqual(document.versions.count(), 2)
        self.assertTrue(all(version.extraction_status == "pending" for version in document.versions.all()))
        evidence = document.events.get(action="version_added", snapshot__current_version=2).snapshot["action_details"]["content_change"]
        self.assertEqual(evidence, {"from_version": 1, "to_version": 2, "before_sha256": versions[0].sha256, "after_sha256": versions[1].sha256})
        audit = AuditEventLog.objects.filter(event_type="records_version_added", object_pk=str(document.pk)).latest("pk")
        self.assertEqual(audit.metadata["content_change"], evidence)
        self.assertNotIn("Delivery", str(audit.metadata))
        empty = BytesIO()
        with zipfile.ZipFile(empty, "w") as package:
            package.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p/></w:body></w:document>')
        add_version(document, SimpleUploadedFile("empty.docx", empty.getvalue()), self.owner, reason="Clear document")
        cleared = self.client.get(f"/api/records/documents/{document.pk}/compare/?before=2&after=3")
        self.assertTrue(cleared.data["text_available"])
        self.assertEqual(cleared.data["counts"], {"added": 0, "removed": 1, "modified": 0})
        # Current permission/inspection checks apply even when text can be extracted.
        versions[1].inspection = {"malware": "infected"}
        versions[1].save(update_fields=["inspection"])
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/compare/?before=1&after=2").status_code, 403)

    def test_comparison_uses_embedded_pdf_text_and_falls_back_for_scans(self):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from reportlab.pdfgen import canvas
        from SL_Records.services import add_version

        def pdf(text):
            stream = BytesIO()
            page = canvas.Canvas(stream)
            if text:
                page.drawString(72, 750, text)
            page.save()
            return stream.getvalue()

        document = self.document()
        for name, text in [("old.pdf", "Original terms"), ("new.pdf", "Revised terms"), ("scan.pdf", "")]:
            add_version(document, SimpleUploadedFile(name, pdf(text), content_type="application/pdf"), self.owner, reason="Capture")
            document.refresh_from_db()
        url = f"/api/records/documents/{document.pk}/compare/"
        response = self.client.get(url, {"before": 1, "after": 2})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["text_available"])
        self.assertIn("-Original terms", response.data["diff"])
        self.assertIn("+Revised terms", response.data["diff"])
        self.assertEqual(response.data["counts"], {"added": 0, "removed": 0, "modified": 1})
        self.assertEqual(response.data["changes"][0]["before"].strip(), "Original terms")
        self.assertEqual(response.data["changes"][0]["after"].strip(), "Revised terms")
        self.assertFalse(response.data["truncated"])
        same = self.client.get(url, {"before": 1, "after": 1})
        self.assertEqual(same.data["counts"], {"added": 0, "removed": 0, "modified": 0})
        self.assertEqual(same.data["changes"], [])
        response = self.client.get(url, {"before": 1, "after": 3})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["text_available"])
        self.assertIsNone(response.data["counts"])
        self.assertIn("OCR", response.data["note"])
        first = document.versions.get(number=1)
        second = document.versions.get(number=2)
        for version, text in [(first, "AAAAAAAAAAAA"), (second, "ZZZZZZZZZZZZ")]:
            version.extraction_status = "complete"
            version.extracted_text = text
            version.save(update_fields=["extraction_status", "extracted_text"])
        different = self.client.get(url, {"before": 1, "after": 2})
        self.assertEqual(different.data["counts"], {"added": 1, "removed": 1, "modified": 0})
        blocked = document.versions.get(number=3)
        blocked.inspection = {"malware": "infected"}
        blocked.save(update_fields=["inspection"])
        self.assertEqual(self.client.get(url, {"before": 1, "after": 3}).status_code, 403)

    def test_workflow_subject_identifies_pinned_file_and_delegation_eligibility(self):
        document = self.document()
        self.upload(document)
        item, _ = self.workflow(document)
        self.client.force_authenticate(self.reader)
        response = self.client.get(f"/api/platform/workflows/inbox/{item.pk}/subject/")
        self.assertEqual(response.status_code, 200, response.data)
        payload = response.data["data"]
        self.assertEqual(payload["subject"]["attachments"][0]["version"], 1)
        self.assertTrue(payload["subject"]["attachments"][0]["authenticated"])
        self.assertTrue(payload["records_review"]["can_delegate"])
        self.assertNotIn(self.foreign_user.pk, [row["id"] for row in payload["records_review"]["users"]])
        self.assertEqual(self.client.get(payload["subject"]["attachments"][0]["url"]).status_code, 200)
        self.assertEqual(self.client.get("/api/platform/workflows/inbox/", {"item": item.pk}).data["data"]["pagination"]["total_count"], 1)

    def test_response_link_and_dispatch_evidence_are_preserved_in_history(self):
        document, reply = self.document(), self.document(title="Reply")
        response = self.client.post(f"/api/records/documents/{document.pk}/registry/", {
            "direction": "outgoing", "action": "dispatch", "reason": "Sent by courier",
            "dispatch_method": "Courier", "dispatch_reference": "TRACK-001", "response_document": reply.pk,
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("Reply", response.data["response_document_label"])
        self.assertEqual(document.events.first().snapshot["registry"]["dispatch_reference"], "TRACK-001")
        document.workflow_status = "in_progress"
        document.save()
        denied = self.client.post(f"/api/records/documents/{document.pk}/registry/", {"action": "complete", "reason": "Done"}, format="json")
        self.assertEqual(denied.status_code, 400)

    def test_hidden_response_document_cannot_be_selected(self):
        document = self.document()
        reply = self.document(owner=self.reader, confidentiality="restricted")
        response = self.client.post(f"/api/records/documents/{document.pk}/registry/", {"direction": "incoming", "response_document": reply.pk, "reason": "Reply"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_indexed_search_ranks_current_text_without_leaking_other_records(self):
        document = self.document(title="Award agreement", confidentiality="restricted")
        self.upload(document, b"obsolete procurement phrase")
        self.upload(document, b"current procurement decision")
        from SL_Records.search import update_search
        update_search(document)
        response = self.client.get("/api/records/documents/", {"q": "procurement decision"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(self.client.get("/api/records/documents/", {"q": "obsolete"}).data["count"], 0)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/documents/", {"q": "procurement"}).data["count"], 0)

    def test_access_explanation_requires_permission_and_names_independent_bases(self):
        document = self.document()
        response = self.client.get(f"/api/records/documents/{document.pk}/access-explanation/", {"user": self.owner.pk})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn("Document owner", response.data["bases"])
        self.assertTrue(response.data["can_view"])
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/access-explanation/", {"user": self.owner.pk}).status_code, 403)

    def test_quarantined_file_cannot_download_preview_compare_or_register(self):
        document = self.document()
        version = self.upload(document)
        version.inspection = {"malware": "infected", "integrity": "verified"}
        version.save()
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/versions/1/download/").status_code, 403)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/compare/?before=1&after=1").status_code, 403)
        self.assertEqual(self.action(document, "register").status_code, 400)

    def test_required_scanner_is_fail_closed_when_unconfigured(self):
        from django.test import override_settings
        document = self.document()
        self.upload(document)
        with override_settings(RECORDS_REQUIRE_MALWARE_SCAN=True, RECORDS_MALWARE_SCANNER=""):
            self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/versions/1/download/").status_code, 403)
            self.assertEqual(self.action(document, "register").status_code, 400)

    def test_inspection_reports_infection_without_retaining_scanner_output(self):
        from django.test import override_settings
        from SL_Records.inspection import inspect_version
        document = self.document()
        version = self.upload(document)
        with override_settings(RECORDS_MALWARE_SCANNER="clamscan"), patch("SL_Records.inspection.shutil.which", return_value="scanner"), patch("SL_Records.inspection.subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stdout = b"confidential filename and contents"
            report = inspect_version(version)
        self.assertEqual(report["malware"], "infected")
        self.assertNotIn("confidential", str(report))
        version.refresh_from_db()
        self.assertEqual(version.extracted_text, "")

    def test_mixed_pdf_ocr_only_renders_pages_missing_embedded_text(self):
        from io import BytesIO
        from PIL import Image
        from unittest.mock import Mock
        from django.core.files.uploadedfile import SimpleUploadedFile
        from SL_Records.services import add_version
        from SL_Records.indexing import extract_version
        document = self.document()
        version = add_version(document, SimpleUploadedFile("mixed.pdf", b"mock pdf"), self.owner, reason="Mixed PDF")
        pages = [Mock(), Mock()]
        pages[0].extract_text.return_value = "Embedded first page"
        pages[1].extract_text.return_value = ""
        reader = Mock(is_encrypted=False, pages=pages)
        def render(args, **kwargs):
            Image.new("RGB", (10, 10), "white").save(args[-1] + ".png")
        with patch("pypdf.PdfReader", return_value=reader), patch("SL_Records.indexing.shutil.which", return_value="pdftoppm"), patch("SL_Records.indexing.subprocess.run", side_effect=render) as run, patch("pytesseract.image_to_string", return_value="OCR second page"):
            self.assertEqual(extract_version(version), "complete")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][run.call_args.args[0].index("-f") + 1], "2")
        version.refresh_from_db()
        self.assertIn("Embedded first page", version.extracted_text)
        self.assertIn("OCR second page", version.extracted_text)

    def test_preservation_package_roundtrip_and_corruption_checks(self):
        import io, json, zipfile
        from django.core.management import call_command
        document = self.document()
        self.upload(document)
        response = self.client.get(f"/api/records/documents/{document.pk}/preservation-package/")
        self.assertEqual(response.status_code, 200)
        package = b"".join(response.streaming_content)
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["versions"][0]["sha256"], document.versions.first().sha256)
        from pathlib import Path
        path = Path(self.files.name) / "record.zip"
        path.write_bytes(package)
        call_command("verify_records_package", str(path), stdout=io.StringIO())
        version = document.versions.first()
        version.sha256 = "0" * 64
        version.save()
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/preservation-package/").status_code, 400)

    def test_disposed_packages_block_files_but_allow_authorized_evidence(self):
        document = self.document(record_status="disposed")
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/preservation-package/").status_code, 403)
        response = self.client.get(f"/api/records/documents/{document.pk}/disposition-report/")
        self.assertEqual(response.status_code, 200)
        import json
        self.assertFalse(json.loads(response.content)["physical_destruction_performed"])

    def test_pdf_signature_verifies_only_with_approved_root_and_intact_bytes(self):
        import io
        from pathlib import Path
        from datetime import datetime, timezone as datetime_timezone
        from asn1crypto import keys, x509 as asn1_x509
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        from django.test import override_settings
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import signers
        from pyhanko_certvalidator.registry import SimpleCertificateStore
        from reportlab.pdfgen import canvas
        from SL_Records.inspection import verify_pdf
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Records test authority")])
        now = datetime.now(datetime_timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False, data_encipherment=False,
                key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
            .sign(key, hashes.SHA256()))
        signer = signers.SimpleSigner(signing_cert=asn1_x509.Certificate.load(certificate.public_bytes(serialization.Encoding.DER)),
            signing_key=keys.PrivateKeyInfo.load(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())),
            cert_registry=SimpleCertificateStore())
        source = io.BytesIO()
        pdf = canvas.Canvas(source, pageCompression=0)
        pdf.drawString(50, 750, "signature test")
        pdf.save()
        source.seek(0)
        signed = signers.sign_pdf(IncrementalPdfFileWriter(source), signature_meta=signers.PdfSignatureMetadata(field_name="Approval"), signer=signer)
        path, root = Path(self.files.name) / "signed.pdf", Path(self.files.name) / "root.pem"
        path.write_bytes(signed.getvalue())
        root.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        with override_settings(RECORDS_SIGNATURE_TRUST_ROOTS=[]):
            self.assertEqual(verify_pdf(path)["signature"], "unverified")
        with override_settings(RECORDS_SIGNATURE_TRUST_ROOTS=[str(root)]):
            self.assertEqual(verify_pdf(path)["signature"], "verified")
            path.write_bytes(path.read_bytes().replace(b"signature test", b"tampered! test"))
            self.assertNotEqual(verify_pdf(path)["signature"], "verified")

    def test_access_revocation_works_after_membership_is_deactivated(self):
        from SL_Records.models import DocumentAccess
        from Platform_Core.models import OrganizationMembership
        document = self.document(confidentiality="restricted")
        DocumentAccess.objects.create(document=document, user=self.reader)
        OrganizationMembership.objects.filter(user=self.reader).update(is_active=False)
        response = self.action(document, "revoke-access", user_id=self.reader.pk)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(document.access_grants.exists())

    def test_numeric_conditions_accept_equivalent_legacy_text_values(self):
        from SL_Records.metadata import condition_matches
        fields = {"amount": {"field_type": "currency"}, "confirmed": {"field_type": "boolean"}}
        self.assertTrue(condition_matches({"amount": "100.00", "confirmed": True}, {"amount": 100, "confirmed": True}, fields))
        self.assertFalse(condition_matches({"amount": True}, {"amount": 1}, fields))
        self.assertFalse(condition_matches({"confirmed": 1}, {"confirmed": True}, fields))

    def test_file_plan_descendants_keep_tenant_and_document_scope(self):
        from SL_Records.models import Classification
        root = Classification.objects.create(tenant=self.tenant, code="ROOT", name="Root", level="department")
        child = Classification.objects.create(tenant=self.tenant, code="CHILD", name="Child", level="activity", parent=root)
        direct = self.document(classification=root)
        nested = self.document(classification=child)
        hidden = self.document(classification=child, owner=self.reader, confidentiality="restricted")
        exact = self.client.get("/api/records/documents/", {"classification": root.pk})
        self.assertEqual({row["id"] for row in exact.data["results"]}, {direct.pk})
        subtree = self.client.get("/api/records/documents/", {"classification": root.pk, "include_descendants": "true"})
        self.assertEqual({row["id"] for row in subtree.data["results"]}, {direct.pk, nested.pk})
        self.assertNotIn(hidden.pk, {row["id"] for row in subtree.data["results"]})

    def test_governance_queues_are_scoped_and_separate_due_from_pending(self):
        due = self.document(record_status="record", retention_due=timezone.localdate() - timedelta(days=1))
        pending = self.document(record_status="disposition_pending", retention_due=timezone.localdate())
        future = self.document(record_status="record", retention_due=timezone.localdate() + timedelta(days=20))
        hidden = self.document(record_status="record", retention_due=timezone.localdate(), owner=self.reader, confidentiality="restricted")
        LegalHold.objects.create(document=due, reason="Hold blocks disposition", placed_by=self.owner)
        LegalHold.objects.create(document=hidden, reason="Secret hold", placed_by=self.reader)
        for name, expected in [("due", {due.pk}), ("pending", {pending.pk}), ("holds", {due.pk})]:
            response = self.client.get("/api/records/documents/", {"governance": name})
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual({row["id"] for row in response.data["results"]}, expected)
            if name == "holds":
                self.assertEqual(response.data["results"][0]["active_hold_summary"], {"reason": "Hold blocks disposition", "count": 1})
        self.assertEqual(self.client.get("/api/records/documents/", {"governance": "destroy"}).status_code, 400)

    def test_governance_history_obeys_document_visibility_and_paginates(self):
        from SL_Records.services import event
        visible = self.document(record_status="archived", title="Visible archive")
        hidden = self.document(record_status="archived", owner=self.reader, confidentiality="restricted", title="Private archive")
        event(visible, self.owner, "archive")
        event(visible, self.owner, "approve-disposition")
        event(visible, self.owner, "hold")
        event(hidden, self.reader, "archive")
        response = self.client.get("/api/records/governance/history/", {"page_size": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(response.data["results"][0]["document_id"], visible.pk)
        self.assertEqual(response.data["results"][0]["action"], "approve-disposition")
        visible.title = "Renamed archive"
        visible.save(update_fields=["title"])
        response = self.client.get("/api/records/governance/history/", {"q": "Visible archive"})
        self.assertEqual(response.data["count"], 2)
        response = self.client.get("/api/records/governance/history/", {"q": "Private"})
        self.assertEqual(response.data["count"], 0)
