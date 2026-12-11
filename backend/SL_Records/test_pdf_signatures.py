"""Signature classification must tolerate unsigned exports without weakening trust."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from pyhanko.pdf_utils.misc import PdfStrictReadError
from pyhanko.pdf_utils.reader import PdfFileReader

from .inspection import verify_pdf


class PdfSignatureClassificationTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix="records-signature-test-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "export.pdf"

    def write_unsigned_pdf(self, generation=0):
        # A generation-1 object that was never freed reproduces the defective
        # cross-reference in otherwise readable PDFs from some export tools.
        objects = [
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
            f"2 0 obj\n<< /Type /Pages /Kids [3 {generation} R] /Count 1 >>\nendobj\n".encode(),
            f"3 {generation} obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n".encode(),
        ]
        body = b"%PDF-1.7\n"
        offsets = []
        for obj in objects:
            offsets.append(len(body))
            body += obj
        start = len(body)
        body += b"xref\n0 4\n0000000000 65535 f \n"
        for offset, gen in zip(offsets, [0, 0, generation]):
            body += f"{offset:010d} {gen:05d} n \n".encode()
        body += f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
        self.path.write_bytes(body)
        return body

    @override_settings(RECORDS_SIGNATURE_TRUST_ROOTS=["nonexistent-trust-root.pem"])
    def test_unsigned_pdf_needs_no_signing_certificate(self):
        self.write_unsigned_pdf()
        self.assertEqual(verify_pdf(self.path), {"signature": "unsigned"})

    def test_recoverable_unsigned_export_is_unsigned_without_rewriting_it(self):
        original = self.write_unsigned_pdf(generation=1)
        with self.path.open("rb") as source:
            with self.assertRaises(PdfStrictReadError):
                PdfFileReader(source)
        self.assertEqual(verify_pdf(self.path), {"signature": "unsigned"})
        self.assertEqual(self.path.read_bytes(), original)

    def test_tolerant_parser_never_verifies_a_signed_pdf(self):
        self.write_unsigned_pdf()
        with patch("pyhanko.pdf_utils.reader.PdfFileReader", side_effect=[
            PdfStrictReadError("ambiguous structure"),
            SimpleNamespace(embedded_signatures=[object()]),
        ]) as reader, patch("pyhanko.sign.validation.validate_pdf_signature") as validate:
            result = verify_pdf(self.path)
        self.assertEqual(result["signature"], "failed")
        self.assertEqual(result["signature_reason"], "pdf_structure")
        self.assertEqual(reader.call_args_list[1].kwargs, {"strict": False})
        validate.assert_not_called()

    def test_unreadable_file_is_never_reported_unsigned_or_verified(self):
        self.path.write_bytes(b"This is not a PDF")
        result = verify_pdf(self.path)
        self.assertEqual(result["signature"], "failed")
        self.assertEqual(result["signature_reason"], "verification_error")

    def test_unavailable_checker_is_actionable_without_claiming_invalid_signature(self):
        self.write_unsigned_pdf()
        with patch("pyhanko.pdf_utils.reader.PdfFileReader", side_effect=ImportError("missing dependency")):
            result = verify_pdf(self.path)
        self.assertEqual(result["signature"], "failed")
        self.assertEqual(result["signature_reason"], "verifier_unavailable")
