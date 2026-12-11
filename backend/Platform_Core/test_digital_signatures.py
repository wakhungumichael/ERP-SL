import hashlib
import os
from datetime import datetime, timedelta, timezone as dt_timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import FileSystemStorage
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient

from Platform_Core.models import DigitalSigningPolicy, DigitalSignatureRequest, OrganizationMembership, Tenant, ModuleDefinition, TenantModuleActivation
from Platform_Core.signature_verification import verify_pdf_signature
from SL_Records.models import Document, DocumentAccess, DocumentVersion, LegalHold
from SL_Records.services import add_version


class DigitalSignatureTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.files = TemporaryDirectory(prefix="digital-signature-tests-")
        cls.directory = Path(cls.files.name)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic organization signing authority")])
        now = datetime.now(dt_timezone.utc)
        cls.certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=None, decipher_only=None), critical=True)
            .sign(key,hashes.SHA256()))
        cls.root = cls.directory / "root.pem"
        cls.bundle = cls.directory / "signer.p12"
        cls.root.write_bytes(cls.certificate.public_bytes(serialization.Encoding.PEM))
        cls.bundle.write_bytes(pkcs12.serialize_key_and_certificates(b"test",key,cls.certificate,None,serialization.BestAvailableEncryption(b"synthetic-password")))
        cls.overrides = override_settings(DIGITAL_SIGNATURE_STORAGE_ROOT=cls.directory/"signatures", RECORDS_STORAGE_ROOT=cls.directory/"records",
            DOCUMENT_SIGNATURE_TRUST_ROOTS=[str(cls.root)], RECORDS_SIGNATURE_TRUST_ROOTS=[str(cls.root)],
            DIGITAL_SIGNATURE_PROFILES={"organization":{"tenant_code":"signing-tests","label":"Synthetic certificate","pkcs12_path":str(cls.bundle),"password_env":"TEST_DOCUMENT_CERT_PASSWORD","trust_roots":[str(cls.root)]}},
            RECORDS_CLAMD_HOST="127.0.0.1", RECORDS_REQUIRE_MALWARE_SCAN=True)
        cls.overrides.enable()
        cls.old_storages = []
        for model, field_name, folder in [(DigitalSignatureRequest,"original_file","signatures"),(DigitalSignatureRequest,"signed_file","signatures"),(DocumentVersion,"file","records")]:
            field = model._meta.get_field(field_name)
            cls.old_storages.append((field,field.storage))
            field.storage = FileSystemStorage(location=cls.directory/folder)
        cls.password = patch.dict(os.environ,{"TEST_DOCUMENT_CERT_PASSWORD":"synthetic-password"})
        cls.password.start()

    @classmethod
    def tearDownClass(cls):
        for field, storage in cls.old_storages:field.storage=storage
        cls.password.stop();cls.overrides.disable();cls.files.cleanup()
        super().tearDownClass()

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Signing tests",code="signing-tests")
        self.foreign = Tenant.objects.create(name="Foreign",code="signing-foreign")
        self.requester = self.user("requester",["request_digital_signature","view_document","change_document"])
        self.signer = self.user("signer",["apply_digital_signature","view_document","change_document"])
        self.stranger = self.user("stranger",["request_digital_signature","apply_digital_signature"])
        self.admin = self.user("settings-admin",[],admin=True)
        module,_=ModuleDefinition.objects.get_or_create(slug="records",defaults={"name":"EDRMS"})
        TenantModuleActivation.objects.create(tenant=self.tenant,module=module,status="enabled")
        self.policy=DigitalSigningPolicy.objects.create(tenant=self.tenant,enabled=True,provider="pkcs12",profile_key="organization")
        self.client=APIClient();self.client.force_authenticate(self.requester)
        self.scan = patch("Platform_Core.malware.scan_with_clamd",return_value="clean")
        self.scan.start();self.addCleanup(self.scan.stop)

    def user(self,name,permissions,admin=False):
        user=User.objects.create_user(name)
        role=Group.objects.create(name=f"tenant:{self.tenant.pk}:{name}")
        role.permissions.set(Permission.objects.filter(codename__in=permissions,content_type__app_label__in=["Platform_Core","SL_Records"]))
        user.groups.add(role)
        OrganizationMembership.objects.create(user=user,tenant=self.tenant,is_default=True,is_org_admin=admin,active_role_group_name=role.name)
        return user

    def pdf(self,text="Original content"):
        stream=BytesIO();doc=canvas.Canvas(stream,pageCompression=0);doc.drawString(50,750,text);doc.save();return stream.getvalue()

    def request(self,record=None):
        values={"title":"A shared PDF","reason":"Authorized execution","signer":self.signer.pk}
        if record:values.update(record_id=record.pk,expected_version=record.current_version)
        else:values["file"]=SimpleUploadedFile("original.pdf",self.pdf(),content_type="application/pdf")
        result=self.client.post("/api/platform/digital-signatures/requests/",values,format="multipart")
        self.assertEqual(result.status_code,201,result.data)
        return result.data["id"]

    def sign(self,id,**values):
        return self.client.post(f"/api/platform/digital-signatures/requests/{id}/",{"action":"sign","confirmed":True,**values},format="multipart")

    def record(self):
        reference=f"SIGN/{Document.objects.count()+1}"
        record=Document.objects.create(tenant=self.tenant,title="An EDRMS contract",reference=reference,owner=self.requester,created_by=self.requester)
        DocumentAccess.objects.create(document=record,user=self.signer,can_edit=True)
        version=add_version(record,SimpleUploadedFile("contract.pdf",self.pdf(reference),content_type="application/pdf"),self.requester,reason="Initial capture")
        version.inspection={"integrity":"verified","malware":"clean","signature":"unsigned"};version.save(update_fields=["inspection"])
        record.refresh_from_db();return record

    def test_managed_signing_preserves_original_verifies_and_rejects_replay(self):
        id=self.request();item=DigitalSignatureRequest.objects.get(pk=id)
        with item.original_file.open('rb') as source:original=source.read()
        self.client.force_authenticate(self.signer)
        result=self.sign(id)
        self.assertEqual(result.status_code,200,result.data)
        item.refresh_from_db();self.assertEqual(item.status,"signed")
        with item.signed_file.open('rb') as source:signed=source.read()
        self.assertTrue(signed.startswith(original));self.assertNotEqual(signed,original)
        path=self.directory/"verify.pdf";path.write_bytes(signed)
        self.assertEqual(verify_pdf_signature(path,trust_roots=[str(self.root)])["signature"],"verified")
        self.assertEqual(self.sign(id).status_code,400)

    def test_edrms_signing_creates_new_version_without_transferring_approval(self):
        record=self.record();record.workflow_status="approved";record.save()
        id=self.request(record);before=record.versions.get(number=1).sha256
        self.client.force_authenticate(self.signer);result=self.sign(id)
        self.assertEqual(result.status_code,200,result.data)
        record.refresh_from_db();self.assertEqual(record.current_version,2);self.assertEqual(record.workflow_status,"draft")
        self.assertEqual(record.versions.get(number=1).sha256,before)
        self.assertTrue(record.versions.get(number=2).is_signed)
        self.assertEqual(result.data["signed_record_version"],2)

    def test_assignment_role_tenant_and_revoked_record_access_are_enforced(self):
        record=self.record();id=self.request(record)
        self.assertEqual(self.sign(id).status_code,403)
        self.client.force_authenticate(self.stranger)
        self.assertEqual(self.client.get(f"/api/platform/digital-signatures/requests/{id}/").status_code,404)
        self.client.force_authenticate(self.signer)
        DocumentAccess.objects.filter(document=record,user=self.signer).delete()
        record.confidentiality="restricted";record.save()
        self.assertEqual(self.client.get("/api/platform/digital-signatures/requests/").data["count"],0)
        self.assertEqual(self.sign(id).status_code,403)
        OrganizationMembership.objects.filter(user=self.signer).update(tenant=self.foreign)
        self.assertEqual(self.client.get(f"/api/platform/digital-signatures/requests/{id}/").status_code,403)

    def test_changed_version_hold_and_official_record_cannot_be_signed(self):
        for restriction in ["version","hold","record","workflow"]:
            with self.subTest(restriction=restriction):
                record=self.record();record.reference+=restriction;record.save()
                id=self.request(record)
                if restriction=="version":add_version(record,SimpleUploadedFile("updated.pdf",self.pdf("Changed content"),content_type="application/pdf"),self.requester,reason="Changed")
                if restriction=="hold":LegalHold.objects.create(document=record,reason="Hold",placed_by=self.requester)
                if restriction=="record":record.record_status="record";record.save()
                if restriction=="workflow":record.workflow_status="in_progress";record.save()
                self.client.force_authenticate(self.signer)
                self.assertEqual(self.sign(id).status_code,400)
                self.client.force_authenticate(self.requester)

    def test_missing_certificate_scanner_and_consent_fail_closed(self):
        id=self.request();self.client.force_authenticate(self.signer)
        self.assertEqual(self.sign(id,confirmed=False).status_code,400)
        with patch.dict(os.environ,{"TEST_DOCUMENT_CERT_PASSWORD":""}):self.assertEqual(self.sign(id).status_code,400)
        with patch("Platform_Core.malware.scan_with_clamd",return_value="infected"):self.assertEqual(self.sign(id).status_code,400)
        self.assertFalse(DigitalSignatureRequest.objects.get(pk=id).signed_file)

    def test_configuration_hides_secrets_and_rejects_foreign_profiles(self):
        self.assertEqual(self.client.get("/api/platform/digital-signatures/settings/").status_code,403)
        self.client.force_authenticate(self.admin)
        response=self.client.get("/api/platform/digital-signatures/settings/")
        self.assertEqual(response.status_code,200)
        self.assertNotIn("pkcs12_path",str(response.data));self.assertNotIn("password_env",str(response.data))
        data={"enabled":True,"provider":"external","profile_key":"foreign","instructions":""}
        self.assertEqual(self.client.put("/api/platform/digital-signatures/settings/",data,format="json").status_code,400)

    def test_external_return_requires_new_signature_correct_identity_and_unchanged_content(self):
        id=self.request();self.client.force_authenticate(self.signer)
        self.policy.provider="external";self.policy.save()
        from django.conf import settings
        profile=dict(settings.DIGITAL_SIGNATURE_PROFILES["organization"])
        profile["signer_certificates"]={str(self.signer.pk):hashlib.sha256(self.certificate.public_bytes(serialization.Encoding.DER)).hexdigest()}
        item=DigitalSignatureRequest.objects.get(pk=id)
        with item.original_file.open('rb') as source:original=source.read()
        from Platform_Core.digital_signatures import load_signer
        from pyhanko.sign import signers
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        signed=signers.sign_pdf(IncrementalPdfFileWriter(BytesIO(original)),signature_meta=signers.PdfSignatureMetadata(field_name="ExternalSigner"),signer=load_signer(profile)).getvalue()
        with override_settings(DIGITAL_SIGNATURE_PROFILES={"organization":profile}):
            self.assertEqual(self.sign(id,file=SimpleUploadedFile("unchanged.pdf",original)).status_code,400)
            self.assertEqual(self.sign(id,file=SimpleUploadedFile("different.pdf",self.pdf("Replacement"))).status_code,400)
            with override_settings(DOCUMENT_SIGNATURE_TRUST_ROOTS=[]):
                bad=dict(profile,trust_roots=[])
                with override_settings(DIGITAL_SIGNATURE_PROFILES={"organization":bad}):self.assertEqual(self.sign(id,file=SimpleUploadedFile("signed.pdf",signed)).status_code,400)
            wrong=dict(profile,signer_certificates={str(self.signer.pk):"0"*64})
            with override_settings(DIGITAL_SIGNATURE_PROFILES={"organization":wrong}):self.assertEqual(self.sign(id,file=SimpleUploadedFile("signed.pdf",signed)).status_code,400)
            response=self.sign(id,file=SimpleUploadedFile("signed.pdf",signed))
            self.assertEqual(response.status_code,200,response.data)
