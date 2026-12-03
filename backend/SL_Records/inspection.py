"""Local malware inspection and offline PDF signature verification.

No uploaded file or certificate is sent to an external service. Trust roots and
the scanner are operator configuration; absence is never reported as verified.
"""
import hashlib
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.utils import timezone


def inspection_blocker(version):
    report = version.inspection or {}
    malware = report.get("malware", "not_configured")
    if malware == "infected":
        return "This file is quarantined because malware was detected. Contact the records custodian."
    if report.get("integrity") == "failed":
        return "File integrity verification failed. Contact the records custodian."
    if getattr(settings, "RECORDS_REQUIRE_MALWARE_SCAN", False) and malware != "clean":
        return "A clean malware inspection is required before this file can be used."
    if getattr(settings, "RECORDS_REQUIRE_VALID_SIGNATURE", False) and report.get("signature") != "verified":
        return "A verified PDF signature is required before this file can be used."
    return None


def inspect_version(version):
    report = {"integrity": "pending", "malware": "not_configured", "signature": "not_checked" if version.original_name.lower().endswith(".pdf") else "not_applicable", "checked_at": timezone.now().isoformat()}
    try:
        with TemporaryDirectory(prefix="records-inspection-") as directory:
            target = Path(directory) / "document.bin"
            digest = hashlib.sha256()
            with version.file.open("rb") as source, target.open("wb") as copied:
                for chunk in source.chunks():
                    digest.update(chunk)
                    copied.write(chunk)
            if digest.hexdigest() != version.sha256:
                report["integrity"] = "failed"
            else:
                report["integrity"] = "verified"
                scanner = getattr(settings, "RECORDS_MALWARE_SCANNER", "")
                if getattr(settings, "RECORDS_CLAMD_HOST", ""):
                    from .malware import scan_with_clamd
                    report["malware"] = scan_with_clamd(target)
                elif scanner:
                    executable = shutil.which(scanner)
                    if not executable:
                        report["malware"] = "failed"
                    else:
                        try:
                            completed = subprocess.run([executable, "--no-summary", str(target)], capture_output=True, timeout=120, check=False)
                            report["malware"] = {0: "clean", 1: "infected"}.get(completed.returncode, "failed")
                        except (OSError, subprocess.TimeoutExpired):
                            report["malware"] = "failed"
                if version.original_name.lower().endswith(".pdf") and report["malware"] != "infected":
                    report.update(verify_pdf(target))
    except Exception:
        report["integrity"] = "failed"
    type(version).objects.filter(pk=version.pk).update(inspection=report)
    version.inspection = report
    if report.get("malware") == "infected" or report.get("integrity") == "failed":
        type(version).objects.filter(pk=version.pk).update(extracted_text="", extraction_status="failed")
    return report


def verify_pdf(path):
    try:
        from asn1crypto import pem, x509
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature, DocumentSecurityStore
        from pyhanko.sign.validation.errors import NoDSSFoundError
        from pyhanko_certvalidator import ValidationContext
        with path.open("rb") as source:
            reader = PdfFileReader(source)
            signatures = reader.embedded_signatures
            if not signatures:
                return {"signature": "unsigned"}
            roots = []
            for location in getattr(settings, "RECORDS_SIGNATURE_TRUST_ROOTS", []):
                data = Path(location).read_bytes()
                if pem.detect(data):
                    _, _, data = pem.unarmor(data)
                roots.append(x509.Certificate.load(data))
            if not roots:
                return {"signature": "unverified", "signature_count": len(signatures), "note": "No approved signature trust roots are configured."}
            context_options = dict(trust_roots=roots, allow_fetching=False, revocation_mode="hard-fail", crls=[], ocsps=[])
            try:
                context = DocumentSecurityStore.read_dss(reader).as_validation_context(context_options)
            except NoDSSFoundError:
                context = ValidationContext(**context_options)
            statuses = [validate_pdf_signature(signature, signer_validation_context=context) for signature in signatures]
            return {"signature": "verified" if all(status.bottom_line for status in statuses) else "invalid_or_untrusted",
                    "signature_count": len(statuses), "note": "Offline validation against configured trust roots. Required revocation evidence must be locally available."}
    except Exception:
        return {"signature": "failed", "note": "Signature validation could not be completed. The uploaded signed-copy label is not verification."}
