"""Trusted code adapters, selected by configuration; never import administrator input."""
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from rest_framework.exceptions import ValidationError


def cipher():
    key = getattr(settings, "SIGNING_CREDENTIAL_KEY", "")
    if not key:
        raise ValidationError("An operator must configure SIGNING_CREDENTIAL_KEY before saving credentials.")
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        raise ValidationError("The signing credential encryption key is unavailable.") from None


def encrypt(value):
    return cipher().encrypt(json.dumps(value).encode()).decode()


def decrypt(value):
    try:
        return json.loads(cipher().decrypt(value.encode()))
    except (InvalidToken, ValueError):
        raise ValidationError("The signing credentials could not be opened.") from None


class UnsupportedOperation(ValidationError):
    default_detail = "This provider adapter does not support the requested operation."


class ProviderAdapter:
    capabilities = frozenset()

    def __init__(self, config):
        self.config = config

    def require(self, operation):
        if operation not in self.capabilities:
            raise UnsupportedOperation()

    def validate_configuration(self):
        raise UnsupportedOperation()

    def authenticate(self):
        raise UnsupportedOperation()

    def submit_document(self, **kwargs):
        raise UnsupportedOperation()

    def create_signing_request(self, **kwargs):
        raise UnsupportedOperation()

    def get_transaction_status(self, **kwargs):
        raise UnsupportedOperation()

    def cancel_signing_request(self, **kwargs):
        raise UnsupportedOperation()

    def retrieve_signed_document(self, **kwargs):
        raise UnsupportedOperation()

    def verify_signature(self, **kwargs):
        raise UnsupportedOperation()

    def get_certificate_information(self, **kwargs):
        raise UnsupportedOperation()

    def get_transaction_cost(self):
        return self.config.transaction_cost, self.config.currency


class ManagedCertificateAdapter(ProviderAdapter):
    capabilities = frozenset({"validate_configuration", "sign", "verify_signature", "get_transaction_cost"})

    def profile(self):
        registry = getattr(settings, "DIGITAL_SIGNATURE_PROFILES", {})
        profile = registry.get(self.config.profile_key, {})
        if profile.get("tenant_code") != self.config.tenant.code:
            raise ValidationError("Provision a certificate profile for this organization.")
        return profile

    def validate_configuration(self):
        from Platform_Core.digital_signatures import load_signer, trust_roots
        profile = self.profile()
        load_signer(profile)
        if not trust_roots(profile):
            raise ValidationError("Configure approved certificate trust roots.")
        return {"ready": True, "capabilities": sorted(self.capabilities)}

    def sign(self, body, request, signatory):
        from io import BytesIO
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import signers
        from Platform_Core.digital_signatures import load_signer
        profile = self.profile()
        if profile.get("identity", "organization") == "individual" and profile.get("user_id") != signatory.user_id:
            raise ValidationError("This certificate belongs to a different signer.")
        from pyhanko.sign.fields import SigFieldSpec
        writer = IncrementalPdfFileWriter(BytesIO(body))
        placement = signatory.fields.filter(field_type__in=["signature", "witness"]).first()
        field_spec = None
        if placement:
            from pypdf import PdfReader
            page = PdfReader(BytesIO(body)).pages[placement.page - 1]
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            box = (int(width * placement.x), int(height * (1 - placement.y - placement.height)),
                int(width * (placement.x + placement.width)), int(height * (1 - placement.y)))
            field_spec = SigFieldSpec(sig_field_name=f"SL_{signatory.id.hex}", on_page=placement.page - 1, box=box)
        return signers.sign_pdf(writer,
            signature_meta=signers.PdfSignatureMetadata(field_name=f"SL_{signatory.id.hex}", reason=request.reason),
            signer=load_signer(profile), new_field_spec=field_spec).getvalue()

    def verify_signature(self, path):
        from Platform_Core.digital_signatures import trust_roots
        from Platform_Core.signature_verification import verify_pdf_signature
        return verify_pdf_signature(path, trust_roots=trust_roots(self.profile()))


ADAPTERS = {"managed_certificate": ManagedCertificateAdapter}


def adapter_for(config):
    # Loading the transport registers only the built-in, reviewed messaging adapter.
    from . import messaging  # noqa: F401
    if not config or not config.active or not config.provider.active:
        raise ValidationError("Select an active provider configuration.")
    adapter = ADAPTERS.get(config.adapter)
    if adapter is None:
        raise ValidationError("This directory entry has no installed integration adapter. Complete provider onboarding first.")
    return adapter(config)
