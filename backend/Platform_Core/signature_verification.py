"""Offline PDF verification shared by ERP modules and standalone products."""
from pathlib import Path


def verify_pdf_signature(path, *, trust_roots):
    try:
        from pyhanko.pdf_utils.misc import PdfStrictReadError
        from pyhanko.pdf_utils.reader import PdfFileReader
        with path.open("rb") as source:
            try:
                reader = PdfFileReader(source)
                signatures = reader.embedded_signatures
            except PdfStrictReadError:
                source.seek(0)
                # Compatibility parsing can classify unsigned exports only.
                # It must never be used for cryptographic verification.
                if not PdfFileReader(source, strict=False).embedded_signatures:
                    return {"signature": "unsigned"}
                return {"signature": "failed", "signature_reason": "pdf_structure",
                        "note": "The PDF structure prevents safe signature verification. Ask the sender for a freshly exported and digitally signed PDF."}
            if not signatures:
                return {"signature": "unsigned"}
            from asn1crypto import pem, x509
            from pyhanko.sign.validation import validate_pdf_signature, DocumentSecurityStore
            from pyhanko.sign.validation.errors import NoDSSFoundError
            from pyhanko_certvalidator import ValidationContext
            roots = []
            for location in trust_roots:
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
    except ImportError:
        return {"signature": "failed", "signature_reason": "verifier_unavailable",
                "note": "The signature checking service is unavailable. Ask an administrator to repair it and run the checks again."}
    except Exception:
        return {"signature": "failed", "signature_reason": "verification_error",
                "note": "Signature validation could not be completed. This does not confirm that the signature is invalid."}
