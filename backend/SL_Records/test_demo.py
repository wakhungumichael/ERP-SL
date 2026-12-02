from io import StringIO
from pathlib import Path
import tempfile

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from Platform_Core.models import OrganizationMembership, Tenant, WorkflowInboxItem
from SL_Records.models import CaptureProfile, Document, DocumentLink, DocumentVersion, RegistryEntry


class RecordsDemoTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = override_settings(RECORDS_STORAGE_ROOT=Path(directory.name) / "private")
        config.enable()
        self.addCleanup(config.disable)
        self.tenant = Tenant.objects.create(code="edms-fixture-check", name="EDMS fixture check")
        self.owner = get_user_model().objects.create_user("edms-fixture-owner")
        self.viewer = get_user_model().objects.create_superuser("edms-fixture-viewer", "fixture@example.test", "testpassword")
        OrganizationMembership.objects.create(user=self.owner, tenant=self.tenant, is_org_admin=True, is_default=True)

    def seed(self):
        call_command("seed_records_demo", tenant=self.tenant.code, user=self.owner.username,
            grant_superuser=self.viewer.username, stdout=StringIO())

    def test_reseeding_preserves_edits_files_and_existing_membership_preferences(self):
        self.seed()
        document = Document.objects.get(tenant=self.tenant, reference="EDMS-DEMO-001")
        document.title = "My edited agreement"
        document.save()
        self.seed()
        document.refresh_from_db()
        self.assertEqual(document.title, "My edited agreement")
        self.assertEqual(Document.objects.filter(tenant=self.tenant).count(), 12)
        self.assertEqual(DocumentVersion.objects.filter(document__tenant=self.tenant).count(), 13)
        self.assertEqual(RegistryEntry.objects.filter(document__tenant=self.tenant).count(), 4)
        self.assertEqual(document.versions.filter(is_signed=True).count(), 1)
        for version in DocumentVersion.objects.filter(document__tenant=self.tenant):
            self.assertTrue(version.file.storage.exists(version.file.name))
        membership = OrganizationMembership.objects.get(user=self.viewer, tenant=self.tenant)
        self.assertFalse(membership.is_default)

    def test_demo_review_can_be_approved_through_the_existing_workflow(self):
        self.seed()
        client = APIClient()
        client.force_authenticate(self.owner)
        document = Document.objects.get(tenant=self.tenant, reference="EDMS-DEMO-003")
        item = WorkflowInboxItem.objects.get(tenant=self.tenant, module_slug="records", entity_id=document.pk)
        response = client.post(f"/api/platform/workflows/inbox/{item.pk}/action/", {"decision": "approve", "comment": "Test review completed"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        document.refresh_from_db()
        self.assertEqual(document.workflow_status, "approved")
        self.assertEqual(document.record_status, "registered")

    def test_records_only_seed_preserves_accounts_and_profile_edits_without_project_objects(self):
        from SL_Projects.models import Project, ProjectTask
        user_count = get_user_model().objects.count()
        for _ in range(2):
            call_command("seed_records_demo", tenant=self.tenant.code, user=self.owner.username,
                         skip_projects=True, stdout=StringIO())
        self.assertFalse(Project.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(ProjectTask.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(DocumentLink.objects.filter(document__tenant=self.tenant).exists())
        self.assertEqual(Document.objects.filter(tenant=self.tenant).count(), 12)
        self.assertEqual(CaptureProfile.objects.filter(tenant=self.tenant).count(), 2)
        self.assertEqual(get_user_model().objects.count(), user_count)
        self.assertFalse(OrganizationMembership.objects.filter(tenant=self.tenant, user=self.viewer).exists())
        profile = CaptureProfile.objects.get(tenant=self.tenant, code="demo-scan-english")
        profile.ocr_language = "swa"
        profile.save()
        call_command("seed_records_demo", tenant=self.tenant.code, user=self.owner.username,
                     skip_projects=True, stdout=StringIO())
        profile.refresh_from_db()
        self.assertEqual(profile.ocr_language, "swa")
