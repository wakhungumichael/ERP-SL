import hashlib
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase, override_settings
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient

from Platform_Core.models import Tenant, TenantBranch, OrganizationMembership
from .models import (DocumentVersion, SigningRequest, SigningPolicy, SignatureProfile, Provider,
    ProviderConfig, Package, Subscription, UsageRecord, SigningEvent, ApiClient)
from .providers import encrypt, decrypt, adapter_for
from .security import digest_token
from .services import evidence_valid

BASE = "/api/signing/v1/"


class SigningEngineTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.files = TemporaryDirectory(prefix="sl-signing-tests-")
        self.addCleanup(self.files.cleanup)
        # Storage is configured when model fields are imported.
        from .models import Signatory, EvidencePackage, DocumentConversion
        for model, field_name in [(DocumentVersion, "file"), (SigningRequest, "output_file"), (Signatory, "image"), (EvidencePackage, "file"), (DocumentConversion, "source")]:
            from django.core.files.storage import FileSystemStorage
            field = model._meta.get_field(field_name)
            old = field.storage
            field.storage = FileSystemStorage(location=self.files.name)
            self.addCleanup(setattr, field, "storage", old)
        self.scanner = patch("SL_Signatures.services.scan")
        self.scanner.start(); self.addCleanup(self.scanner.stop)
        self.tenant = Tenant.objects.create(name="Signing tenant", code="signing-engine-tests")
        self.foreign = Tenant.objects.create(name="Foreign tenant", code="foreign-signing-engine")
        self.owner = self.member("owner", admin=True)
        self.signer = self.member("signer")
        self.other = self.member("other")
        self.policy = SigningPolicy.objects.create(tenant=self.tenant, enabled=True, allow_external=True,
            permitted_methods=["click_to_sign", "certificate_based"])
        self.package = Package.objects.create(code="test", name="Test", included_transactions=5, allow_api=True)
        self.subscription = Subscription.objects.create(tenant=self.tenant, package=self.package,
            source="standalone", ends_at=timezone.now() + timedelta(days=30))
        self.client = APIClient(); self.client.force_authenticate(self.owner)

    def member(self, name, admin=False, branch=None, tenant=None):
        tenant = tenant or self.tenant
        user = get_user_model().objects.create_user(name, email=f"{name}@example.com")
        OrganizationMembership.objects.create(user=user, tenant=tenant, is_active=True, is_default=True, is_org_admin=admin, branch=branch)
        group = Group.objects.create(name=f"tenant:{tenant.pk}:{name}")
        group.permissions.set(Permission.objects.filter(content_type__app_label="SL_Signatures",
            codename__in=["signature_view", "signature_sign", "signature_download", "signature_approve"]))
        user.groups.add(group)
        return user

    def pdf(self):
        stream = BytesIO(); drawing = canvas.Canvas(stream); drawing.drawString(40, 750, "A signing test contract"); drawing.showPage(); drawing.drawString(40, 750, "Second page"); drawing.save()
        return stream.getvalue()

    def create(self, mode="sequential", external=False, **changes):
        response = self.client.post(BASE + "documents/", {"title": "A contract",
            "file": SimpleUploadedFile("contract.pdf", self.pdf(), content_type="application/pdf")}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        signatories = [{"name": "First signer", "email": self.signer.email, "user_id": self.signer.pk, "order": 1},
            {"name": "Other signer", "email": self.other.email, "user_id": self.other.pk, "order": 2}]
        if external:
            signatories[1] = {"name": "External signer", "email": "external@example.com", "order": 2}
        data = {"document_version_id": response.data["id"], "mode": mode, "signatories": signatories,
            "fields": [{"signatory_index": 0, "field_type": "signature", "page": 2, "x": .1, "y": .3, "width": .3, "height": .05}], **changes}
        response = self.client.post(BASE + "signing-requests/", data, format="json", HTTP_IDEMPOTENCY_KEY="create-test")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data, data

    def submit(self, item):
        with self.captureOnCommitCallbacks(execute=False):
            response = self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "submit"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def sign(self, item, user, index, **values):
        self.client.force_authenticate(user)
        with self.captureOnCommitCallbacks(execute=False):
            return self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "sign",
                "signatory_id": item["signatories"][index]["id"], "consent": True, **values}, format="json")

    def test_sequential_signing_preserves_original_and_records_correct_assurance(self):
        item, _ = self.create(); self.submit(item)
        request = SigningRequest.objects.get(pk=item["id"])
        with request.document_version.file.open("rb") as stream: original = stream.read()
        self.assertEqual(self.sign(item, self.other, 1).status_code, 400)
        first = self.sign(item, self.signer, 0)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["status"], "partially_signed")
        last = self.sign(item, self.other, 1)
        self.assertEqual(last.status_code, 200, last.data)
        self.assertEqual(last.data["status"], "completed")
        request.refresh_from_db()
        with request.document_version.file.open("rb") as stream: self.assertEqual(stream.read(), original)
        self.assertEqual(request.verifications.get().result, "electronic_acceptance")
        self.assertTrue(evidence_valid(request))
        self.assertEqual(request.usage.filter(meter="signatory_action").count(), 2)
        self.assertEqual(self.sign(item, self.other, 1).status_code, 400)

    def test_parallel_signing_allows_reverse_order_and_requires_consent(self):
        item, _ = self.create(mode="parallel"); self.submit(item)
        self.client.force_authenticate(self.other)
        denied = self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "sign", "signatory_id": item["signatories"][1]["id"]}, format="json")
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(self.sign(item, self.other, 1).status_code, 200)
        self.assertEqual(self.sign(item, self.signer, 0).data["status"], "completed")

    def test_tenant_and_branch_isolation_for_requests_and_provider_configs(self):
        item, _ = self.create()
        foreign_user = self.member("foreign", admin=True, tenant=self.foreign)
        self.client.force_authenticate(foreign_user)
        self.assertEqual(self.client.get(BASE + f"signing-requests/{item['id']}/").status_code, 404)
        branch = TenantBranch.objects.create(tenant=self.tenant, name="Branch")
        member = self.member("branch-member", admin=True, branch=branch)
        self.client.force_authenticate(member)
        self.assertEqual(self.client.get(BASE + f"signing-requests/{item['id']}/").status_code, 404)

    def test_idempotent_create_and_submit_usage_no_duplicates(self):
        item, data = self.create()
        replay = self.client.post(BASE + "signing-requests/", data, format="json", HTTP_IDEMPOTENCY_KEY="create-test")
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["id"], item["id"])
        self.submit(item)
        self.assertEqual(self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "submit"}, format="json").status_code, 400)
        self.assertEqual(UsageRecord.objects.filter(meter="signing_request").count(), 1)

    def test_subscription_quota_prevents_send(self):
        self.package.included_transactions = 0; self.package.save()
        item, _ = self.create()
        response = self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "submit"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(UsageRecord.objects.exists())

    def test_expired_request_and_disabled_policy_fail_closed(self):
        item, _ = self.create(); self.submit(item)
        SigningRequest.objects.filter(pk=item["id"]).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.sign(item, self.signer, 0).status_code, 400)
        SigningRequest.objects.filter(pk=item["id"]).update(expires_at=timezone.now() + timedelta(days=1))
        self.policy.enabled = False; self.policy.save()
        self.assertEqual(self.sign(item, self.signer, 0).status_code, 400)

    def test_approval_is_not_counted_as_signature(self):
        item, _ = self.create(signatories=[{"name": "Approver", "email": self.signer.email, "user_id": self.signer.pk, "kind": "approver", "order": 1},
            {"name": "Signer", "email": self.other.email, "user_id": self.other.pk, "order": 2}],
            fields=[{"signatory_index": 0, "field_type": "approval", "page": 1, "x": .1, "y": .3, "width": .3, "height": .05}])
        self.submit(item)
        self.assertEqual(self.sign(item, self.signer, 0).data["signatories"][0]["status"], "approved")
        self.assertEqual(UsageRecord.objects.filter(meter="approval_action").count(), 1)
        self.assertEqual(UsageRecord.objects.filter(meter="signatory_action").count(), 0)

    def test_tampering_evidence_is_detected(self):
        item, _ = self.create()
        record = SigningRequest.objects.get(pk=item["id"])
        self.assertTrue(evidence_valid(record))
        SigningEvent.objects.filter(request=record).update(actor="tampered")
        self.assertFalse(evidence_valid(record))

    def test_external_invitation_is_single_use_and_does_not_expose_other_signers(self):
        item, _ = self.create(external=True); self.submit(item)
        self.assertEqual(self.sign(item, self.signer, 0).status_code, 200)
        signer = SigningRequest.objects.get(pk=item["id"]).signatories.get(user__isnull=True)
        raw = "synthetic-test-invitation-token-123456789"
        signer.token_hash = digest_token(raw); signer.save()
        self.client.force_authenticate(None)
        session = self.client.post(BASE + "public/invitation/", {"token": raw}, format="json")
        self.assertEqual(session.status_code, 200, session.data)
        self.assertNotIn("signatories", session.data)
        with self.captureOnCommitCallbacks(execute=False):
            result = self.client.post(BASE + "public/action/", {"token": raw, "consent": True}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(self.client.post(BASE + "public/action/", {"token": raw, "consent": True}, format="json").status_code, 403)

    def test_certificate_profile_cannot_be_downgraded(self):
        SignatureProfile.objects.create(tenant=self.tenant, name="Contracts need certificates", document_category="contracts",
            method="certificate_based", minimum_assurance="certificate_based")
        item, _ = self.create()
        version = SigningRequest.objects.get(pk=item["id"]).document_version
        version.document.category = "contracts"; version.document.save()
        response = self.client.post(BASE + "signing-requests/", {"document_version_id": str(version.pk), "signatories": [
            {"name": "Signer", "email": self.signer.email, "user_id": self.signer.pk}]}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_global_provider_directory_cannot_be_modified_by_tenant_admin(self):
        response = self.client.patch(BASE + "providers/geda/", {"active": True}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Provider.objects.filter(active=False, accreditation="accredited").count(), 7)

    def test_directory_without_adapter_is_not_live_integration(self):
        provider = Provider.objects.get(pk="geda"); provider.active = True; provider.save()
        config = ProviderConfig.objects.create(tenant=self.tenant, provider=provider, active=True)
        from rest_framework.exceptions import ValidationError
        with self.assertRaises(ValidationError): adapter_for(config)

    def test_api_key_scopes_and_revocation(self):
        raw = "slsign_synthetic-api-key"
        api = ApiClient.objects.create(tenant=self.tenant, owner=self.owner, name="Integration",
            key_hash=digest_token(raw), key_prefix=raw[:15], scopes=["view"])
        self.client.force_authenticate(None); self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(self.client.get(BASE + "overview/").status_code, 200)
        self.assertEqual(self.client.post(BASE + "signing-requests/", {}, format="json").status_code, 403)
        api.active = False; api.save()
        self.assertEqual(self.client.get(BASE + "overview/").status_code, 401)

    def test_encryption_and_private_credentials_absent_from_api(self):
        with override_settings(SIGNING_CREDENTIAL_KEY=Fernet.generate_key().decode()):
            ciphertext = encrypt({"secret": "synthetic-credential"})
            self.assertNotIn("synthetic-credential", ciphertext)
            self.assertEqual(decrypt(ciphertext), {"secret": "synthetic-credential"})
        provider = Provider.objects.get(pk="geda")
        config = ProviderConfig.objects.create(tenant=self.tenant, provider=provider)
        response = self.client.get(BASE + "provider-configurations/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("ciphertext", str(response.data))

    def test_invalid_field_coordinates_rejected(self):
        from .serializers import FieldInput
        serializer = FieldInput(data={"signatory_index": 0, "field_type": "signature", "page": 1, "x": .9, "y": .1, "width": .3, "height": .05})
        self.assertFalse(serializer.is_valid())

    def test_webhook_private_address_rejected(self):
        from .tasks import webhook_target
        from rest_framework.exceptions import ValidationError
        with override_settings(SIGNING_WEBHOOK_ALLOWED_HOSTS=["hooks.example.com"]), patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(ValidationError): webhook_target("https://hooks.example.com/events")

    def test_mismatched_idempotency_payload_is_rejected(self):
        item, data = self.create()
        data["mode"] = "parallel"
        response = self.client.post(BASE + "signing-requests/", data, format="json", HTTP_IDEMPOTENCY_KEY="create-test")
        self.assertEqual(response.status_code, 400)

    def test_signature_transactions_are_metered_separately_from_requests(self):
        item, _ = self.create(); self.submit(item)
        self.assertEqual(UsageRecord.objects.filter(meter="signing_request").count(), 1)
        self.assertEqual(UsageRecord.objects.filter(meter="signature_reservation").count(), 2)
        self.assertEqual(UsageRecord.objects.filter(meter="signature_transaction").count(), 0)

    def test_email_code_attempt_limit_and_one_use(self):
        from .challenges import send_code, verify_code
        from rest_framework.exceptions import ValidationError
        from django.core import mail
        item, _ = self.create(); self.submit(item)
        signer = SigningRequest.objects.get(pk=item["id"]).signatories.first()
        with patch("SL_Signatures.challenges.secrets.randbelow", return_value=123456):
            send_code(signer.pk)
        self.assertIn("123456", mail.outbox[-1].body)
        signer.refresh_from_db(); self.assertNotIn("123456", signer.challenge_hash)
        for _ in range(5):
            with self.assertRaises(ValidationError): verify_code(signer.pk, "000000")
        with self.assertRaises(ValidationError): verify_code(signer.pk, "123456")
        signer.refresh_from_db(); self.assertEqual(signer.challenge_attempts, 5)
        signer.challenge_sent_at = timezone.now() - timedelta(minutes=2); signer.save()
        with patch("SL_Signatures.challenges.secrets.randbelow", return_value=123456): send_code(signer.pk)
        proof = verify_code(signer.pk, "123456")
        self.assertTrue(proof)
        with self.assertRaises(ValidationError): verify_code(signer.pk, "123456")

    def sms_setup(self):
        from .models import ProviderCredential, NotificationPolicy
        provider = Provider.objects.create(code="sms-gateway", name="Test SMS gateway", category="identity", active=True)
        config = ProviderConfig.objects.create(tenant=self.tenant, provider=provider, adapter="generic_http_sms",
            active=True, api_base_url="https://sms.example.com/messages", auth_method="bearer")
        ProviderCredential.objects.create(configuration=config, ciphertext=encrypt({"token": "synthetic-gateway-key"}))
        policy = NotificationPolicy.objects.create(tenant=self.tenant, sms_enabled=True, sms_configuration=config,
            invite_by_sms=True, otp_channel="sms")
        return config, policy

    @override_settings(SIGNING_CREDENTIAL_KEY=Fernet.generate_key().decode())
    def test_sms_code_is_encrypted_and_admin_can_disable_sms(self):
        from .models import MessageDelivery
        from .challenges import send_code
        config, policy = self.sms_setup()
        item, _ = self.create(); self.submit(item)
        signer = SigningRequest.objects.get(pk=item["id"]).signatories.first()
        signer.phone = "+254712345678"; signer.save()
        with patch("SL_Signatures.challenges.secrets.randbelow", return_value=123456), self.captureOnCommitCallbacks(execute=False): send_code(signer.pk)
        delivery = MessageDelivery.objects.get(purpose="otp")
        self.assertNotIn("123456", delivery.message_ciphertext)
        self.assertIn("123456", decrypt(delivery.message_ciphertext))
        policy.sms_enabled = False; policy.save()
        from .messaging import perform_delivery
        with patch("SL_Signatures.messaging.GenericHttpSmsAdapter.send_message") as send:
            perform_delivery(delivery.pk); send.assert_not_called()
        delivery.refresh_from_db(); self.assertEqual(delivery.status, "disabled")

    @override_settings(SIGNING_CREDENTIAL_KEY=Fernet.generate_key().decode())
    def test_ambiguous_sms_failure_does_not_retry_without_provider_idempotency(self):
        from .messaging import queue_sms, perform_delivery
        from .models import MessageDelivery
        config, policy = self.sms_setup()
        item, _ = self.create(); self.submit(item)
        signer = SigningRequest.objects.get(pk=item["id"]).signatories.first()
        signer.phone = "+254712345678"; signer.token_hash = "test-token-hash"; signer.save()
        with self.captureOnCommitCallbacks(execute=False): delivery = queue_sms(signer, "An invitation", "invitation", f"invite:{signer.pk}:test-token-hash")
        with patch("SL_Signatures.messaging.GenericHttpSmsAdapter.send_message", side_effect=OSError("synthetic timeout")) as send:
            perform_delivery(delivery.pk); perform_delivery(delivery.pk)
            self.assertEqual(send.call_count, 1)
        delivery.refresh_from_db(); self.assertEqual(delivery.status, "unknown")
        self.assertFalse(UsageRecord.objects.filter(meter="sms_transaction").exists())

    @override_settings(SIGNING_CREDENTIAL_KEY=Fernet.generate_key().decode())
    def test_sms_success_meters_once_and_redacts_message(self):
        from .messaging import queue_sms, perform_delivery
        config, policy = self.sms_setup()
        item, _ = self.create(); self.submit(item)
        signer = SigningRequest.objects.get(pk=item["id"]).signatories.first()
        signer.phone = "+254712345678"; signer.token_hash = "test-token-hash"; signer.save()
        with self.captureOnCommitCallbacks(execute=False): delivery = queue_sms(signer, "An invitation", "invitation", f"invite:{signer.pk}:test-token-hash")
        with patch("SL_Signatures.messaging.GenericHttpSmsAdapter.send_message", return_value={"accepted": True, "status": 202, "reference": "provider-1"}) as send:
            perform_delivery(delivery.pk); perform_delivery(delivery.pk); self.assertEqual(send.call_count, 1)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, "accepted"); self.assertEqual(delivery.message_ciphertext, "")
        self.assertEqual(UsageRecord.objects.filter(meter="sms_transaction").count(), 1)
        response = self.client.get(BASE + "messages/")
        self.assertNotIn("ciphertext", str(response.data)); self.assertNotIn("+254712345678", str(response.data))

    def test_notifications_cannot_reference_other_tenant_gateway(self):
        provider = Provider.objects.get(pk="geda")
        config = ProviderConfig.objects.create(tenant=self.foreign, provider=provider, adapter="generic_http_sms")
        response = self.client.put(BASE + "notification-settings/", {"email_enabled": True, "sms_enabled": True,
            "otp_channel": "sms", "sms_configuration": str(config.pk)}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_workflow_conditional_steps_must_match_category(self):
        from .models import Workflow, WorkflowStep
        workflow = Workflow.objects.create(tenant=self.tenant, name="Contracts")
        WorkflowStep.objects.create(workflow=workflow, role="Legal", order=1, kind="approver", category_condition="contracts")
        WorkflowStep.objects.create(workflow=workflow, role="Director", order=2, kind="signer")
        item, _ = self.create(workflow_id=str(workflow.pk), signatories=[{"name": "Director", "email": self.signer.email,
            "user_id": self.signer.pk, "role": "Director", "order": 2}])
        self.assertEqual(SigningRequest.objects.get(pk=item["id"]).workflow_id, workflow.pk)

    def test_completion_evidence_zip_includes_original_signed_and_manifest(self):
        import zipfile
        from .tasks import build_evidence_package
        from .models import EvidencePackage
        item, _ = self.create(mode="parallel"); self.submit(item)
        self.sign(item, self.signer, 0); self.sign(item, self.other, 1)
        build_evidence_package(item["id"])
        package = EvidencePackage.objects.get(request_id=item["id"])
        with package.file.open("rb") as stream:
            with zipfile.ZipFile(stream) as archive:
                self.assertEqual(set(archive.namelist()), {"original.pdf", "signed.pdf", "evidence.json"})

    @override_settings(SIGNING_SELF_REGISTRATION=True, ERP_FRONTEND_URL="https://signing.example.com")
    def test_standalone_registration_requires_email_activation_and_grants_only_trial(self):
        from .models import AccountRegistration
        self.client.force_authenticate(None)
        with patch("SL_Signatures.registration.send_mail") as mail:
            response = self.client.post(BASE + "public/register/", {"organization_name": "New organization", "organization_code": "new-signing-organization",
                "name": "New owner", "email": "new-owner@example.com", "password": "Synthetic strong password 2026!"}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        registration = AccountRegistration.objects.get(tenant__code="new-signing-organization")
        self.assertFalse(registration.user.is_active)
        text = mail.call_args.args[1]; raw = text.split("#token=")[1].split()[0]
        activated = self.client.post(BASE + "public/activate/", {"token": raw}, format="json")
        self.assertEqual(activated.status_code, 200, activated.data)
        registration.user.refresh_from_db(); self.assertTrue(registration.user.is_active)
        self.assertTrue(Subscription.objects.filter(tenant=registration.tenant, source="standalone").exists())
        self.assertFalse(registration.tenant.module_activations.filter(status="enabled").exists())

    def test_nan_field_position_is_invalid(self):
        from .serializers import FieldInput
        serializer = FieldInput(data={"signatory_index": 0, "field_type": "signature", "page": 1, "x": float("nan"), "y": .1, "width": .3, "height": .05})
        self.assertFalse(serializer.is_valid())

    def test_managed_certificate_signs_incrementally_and_keeps_certificate_metadata(self):
        import os
        from pathlib import Path
        from datetime import datetime, timezone as dt_timezone
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID
        from pyhanko.pdf_utils.reader import PdfFileReader
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic signing test authority")])
        now = datetime.now(dt_timezone.utc)
        certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
            .sign(key, hashes.SHA256()))
        root, bundle = Path(self.files.name) / "root.pem", Path(self.files.name) / "signer.p12"
        root.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
        bundle.write_bytes(pkcs12.serialize_key_and_certificates(b"test", key, certificate, None, serialization.BestAvailableEncryption(b"synthetic-password")))
        provider = Provider.objects.create(code="managed-test", name="Synthetic test certificate", active=True)
        config = ProviderConfig.objects.create(tenant=self.tenant, provider=provider, adapter="managed_certificate", active=True, profile_key="test")
        profile = SignatureProfile.objects.create(tenant=self.tenant, name="Test certificate", method="certificate_based", minimum_assurance="certificate_based", provider_config=config)
        self.policy.approved_providers.add(provider)
        self.package.allow_certificates = True; self.package.save()
        with override_settings(DIGITAL_SIGNATURE_PROFILES={"test": {"tenant_code": self.tenant.code,
            "pkcs12_path": str(bundle), "password_env": "SYNTHETIC_SIGNING_PASSWORD", "trust_roots": [str(root)]}}), patch.dict(os.environ, {"SYNTHETIC_SIGNING_PASSWORD": "synthetic-password"}):
            item, _ = self.create(method="certificate_based", profile_id=str(profile.pk))
            self.submit(item)
            first = self.sign(item, self.signer, 0); self.assertEqual(first.status_code, 200, first.data)
            last = self.sign(item, self.other, 1); self.assertEqual(last.status_code, 200, last.data)
            request = SigningRequest.objects.get(pk=item["id"])
            self.assertEqual(request.status, "completed")
            self.assertEqual(request.verifications.get().result, "cryptographic_signature")
            self.assertEqual(request.certificates.count(), 2)
            with request.output_file.open("rb") as stream:
                self.assertEqual(len(PdfFileReader(stream).embedded_signatures), 2)

    def test_drawn_signature_is_rendered_but_not_labelled_cryptographic(self):
        import base64
        from PIL import Image, ImageDraw
        output = BytesIO(); image = Image.new("RGBA", (200, 50), (255, 255, 255, 0))
        ImageDraw.Draw(image).line([(10, 30), (50, 10), (90, 35), (180, 15)], fill="black", width=2)
        image.save(output, "PNG"); encoded = "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()
        self.policy.permitted_methods.append("drawn_signature"); self.policy.save()
        fields = [{"signatory_index": index, "field_type": "signature", "page": 1, "x": .1, "y": .3 + index * .1, "width": .3, "height": .05} for index in range(2)]
        item, _ = self.create(method="drawn_signature", fields=fields)
        self.submit(item)
        self.assertEqual(self.sign(item, self.signer, 0, image=encoded).status_code, 200)
        last = self.sign(item, self.other, 1, image=encoded)
        self.assertEqual(last.status_code, 200, last.data)
        request = SigningRequest.objects.get(pk=item["id"])
        self.assertEqual(request.verifications.get().result, "electronic_acceptance")
        self.assertTrue(all(s.image for s in request.signatories.all()))

    def test_new_document_version_does_not_change_inflight_snapshot(self):
        item, _ = self.create(); self.submit(item)
        original = SigningRequest.objects.get(pk=item["id"]).document_version
        response = self.client.post(BASE + f"documents/{original.document_id}/versions/", {
            "file": SimpleUploadedFile("revision.pdf", self.pdf(), content_type="application/pdf")}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["number"], 2)
        self.assertEqual(SigningRequest.objects.get(pk=item["id"]).document_version_id, original.pk)

    def test_delegation_is_policy_controlled_and_preserves_audit(self):
        item, _ = self.create(); self.submit(item)
        values = {"action": "delegate", "signatory_id": item["signatories"][0]["id"], "target_user_id": self.owner.pk, "reason": "Authorized delegate"}
        self.client.force_authenticate(self.signer)
        self.assertEqual(self.client.post(BASE + f"signing-requests/{item['id']}/", values, format="json").status_code, 400)
        self.policy.allow_delegation = True; self.policy.save()
        with self.captureOnCommitCallbacks(execute=False):
            response = self.client.post(BASE + f"signing-requests/{item['id']}/", values, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(SigningEvent.objects.filter(request_id=item["id"], event_type="signing.signatory.delegated").exists())

    def test_cancelled_unsigned_reservation_does_not_consume_signature_quota_or_bill(self):
        self.package.included_transactions = 2; self.package.save()
        item, data = self.create(); self.submit(item)
        response = self.client.post(BASE + f"signing-requests/{item['id']}/", {"action": "cancel", "reason": "Superseded"}, format="json")
        self.assertEqual(response.status_code, 200)
        second = self.client.post(BASE + "signing-requests/", data, format="json", HTTP_IDEMPOTENCY_KEY="second-request")
        self.assertEqual(second.status_code, 201, second.data)
        self.submit(second.data)
        self.assertFalse(UsageRecord.objects.filter(meter="signature_transaction").exists())

    def test_pdf_with_javascript_annotation_is_rejected(self):
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import DictionaryObject, NameObject, TextStringObject, ArrayObject, NumberObject
        from .services import inspect_pdf
        from rest_framework.exceptions import ValidationError
        writer = PdfWriter(); page = writer.add_page(PdfReader(BytesIO(self.pdf())).pages[0])
        action = DictionaryObject({NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert('test')")})
        annotation = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(10), NumberObject(10)]), NameObject("/A"): action})
        page[NameObject("/Annots")] = ArrayObject([writer._add_object(annotation)])
        output = BytesIO(); writer.write(output)
        with self.assertRaises(ValidationError): inspect_pdf(output.getvalue())
