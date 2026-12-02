from django.contrib.auth.models import Group, Permission, User
from types import SimpleNamespace
from django.test import TestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from Platform_Core.models import OrganizationMembership, WorkflowInboxItem
from SL_Records.access import visible_documents
from SL_Records.models import DocumentAccess
from SL_Records.workflows import approval_metadata
from SL_Records import tests as records_fixtures


class ClassifiedAccessTests(TestCase):
    setUp = records_fixtures.RecordsTests.setUp
    document = records_fixtures.RecordsTests.document
    upload = records_fixtures.RecordsTests.upload

    def test_active_role_is_required_even_for_owner_grants_and_administrators(self):
        document = self.document(owner=self.reader, custodian=self.reader, confidentiality="restricted", role_restricted=True)
        version = self.upload(document)
        DocumentAccess.objects.create(document=document, user=self.reader, can_edit=True)
        admin = User.objects.create_user("restricted-admin")
        OrganizationMembership.objects.create(user=admin, tenant=self.tenant, is_default=True, is_org_admin=True)
        self.assertFalse(visible_documents(self.reader).filter(pk=document.pk).exists())
        self.assertFalse(visible_documents(admin).filter(pk=document.pk).exists())
        client = APIClient()
        client.force_authenticate(self.reader)
        self.assertEqual(client.get(f"/api/records/documents/{document.pk}/").status_code, 404)
        self.assertEqual(client.get(f"/api/records/documents/{document.pk}/versions/{version.number}/download/").status_code, 404)
        item = WorkflowInboxItem.objects.create(tenant=self.tenant, module_slug="records", entity_type="document", entity_id=document.pk, title="Sensitive title", assigned_user=self.reader)
        self.assertEqual(client.get(f"/api/platform/workflows/inbox/{item.pk}/subject/").status_code, 403)
        permission = Permission.objects.get(content_type__app_label="SL_Records", codename="view_classified_document")
        self.reader_role.permissions.add(permission)
        self.assertTrue(visible_documents(self.reader).filter(pk=document.pk).exists())
        self.assertEqual(client.get(f"/api/records/documents/{document.pk}/").status_code, 200)
        other = Group.objects.create(name=f"tenant:{self.tenant.pk}:Other role")
        self.reader.groups.add(other)
        OrganizationMembership.objects.filter(user=self.reader, tenant=self.tenant).update(active_role_group_name=other.name)
        self.assertFalse(visible_documents(self.reader).filter(pk=document.pk).exists())
        self.assertEqual(client.get(f"/api/records/documents/{document.pk}/").status_code, 404)

    def test_capture_requires_explicit_permission_and_restricted_confidentiality(self):
        self.client.force_authenticate(self.reader)
        self.reader_role.permissions.add(Permission.objects.get(content_type__app_label="SL_Records", codename="add_document"))
        data = {"title": "Classified", "confidentiality": "restricted", "role_restricted": True}
        self.assertEqual(self.client.post("/api/records/documents/", data, format="json").status_code, 400)
        self.client.force_authenticate(self.owner)
        data["confidentiality"] = "internal"
        self.assertEqual(self.client.post("/api/records/documents/", data, format="json").status_code, 400)
        data["confidentiality"] = "restricted"
        result = self.client.post("/api/records/documents/", data, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertTrue(result.data["role_restricted"])

    def test_classified_workflow_requires_permission_on_the_reviewer_role(self):
        node = SimpleNamespace(assigned_user_id=None, approval_group_id=self.reader_role.pk, approval_group=self.reader_role, approval_mode="single", required_approvals=1)
        with self.assertRaises(ValidationError):
            approval_metadata(node, self.tenant, classified=True)
        self.reader_role.permissions.add(Permission.objects.get(content_type__app_label="SL_Records", codename="view_classified_document"))
        self.assertIn(self.reader.pk, approval_metadata(node, self.tenant, classified=True)["records_approvers"])
