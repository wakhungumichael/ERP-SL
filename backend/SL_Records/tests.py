import io
import json
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from Platform_Core.models import (OrganizationMembership, SystemNotification, Tenant, TenantBranch,
    WorkflowDefinition, WorkflowEntityBinding, WorkflowInboxItem, WorkflowNodeDefinition)
from SL_Projects.models import Project, ProjectDocument, ProjectTask
from SL_Records.access import visible_documents
from SL_Records.metadata import template, validate_metadata
from SL_Records.models import (Classification, DataClass, Descriptor, Document, DocumentAccess, DocumentLink,
    DocumentVersion, LegalHold, MetadataField, NumberingSequence, RegistryEntry, RetentionSchedule)
from SL_Records.services import add_version, next_reference


class RecordsTests(TestCase):
    def test_registry_list_and_summaries_use_the_same_document_access_scope(self):
        due = timezone.localdate() - timedelta(days=2)
        visible = self.document(title="UI registry example")
        RegistryEntry.objects.create(document=visible, direction="incoming", due_date=due)
        self.document(title="Not correspondence")
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        RegistryEntry.objects.create(document=hidden, direction="incoming", due_date=due)
        response = self.client.get("/api/records/documents/", {"registry": "true"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["summary"]["pending"], 1)
        self.assertEqual(response.data["summary"]["overdue"], 1)
        self.assertEqual(response.data["results"][0]["registry"]["due_date"], due.isoformat())
        visible.registry.completed_at = timezone.now()
        visible.registry.save()
        response = self.client.get("/api/records/documents/", {"registry": "true", "completed": "true"})
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["summary"]["pending"], 0)
        self.assertEqual(response.data["summary"]["completed"], 1)
        self.assertEqual(self.client.get("/api/records/documents/", {"ordering": "unknown"}).status_code, 400)

    def setUp(self):
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        settings = override_settings(MEDIA_ROOT=Path(self.files.name) / "media", RECORDS_STORAGE_ROOT=Path(self.files.name) / "private")
        settings.enable()
        self.addCleanup(settings.disable)
        self.tenant = Tenant.objects.create(name="Records tenant", code="records-test", is_active=True)
        self.foreign = Tenant.objects.create(name="Foreign tenant", code="records-foreign", is_active=True)
        self.branch = TenantBranch.objects.create(tenant=self.tenant, name="Main")
        self.other_branch = TenantBranch.objects.create(tenant=self.tenant, name="Other")
        self.owner = User.objects.create_user("records-owner")
        self.reader = User.objects.create_user("records-reader")
        self.approver = User.objects.create_user("records-approver")
        self.foreign_user = User.objects.create_user("records-foreign")
        self.editor_role = Group.objects.create(name=f"tenant:{self.tenant.pk}:Records managers")
        self.reader_role = Group.objects.create(name=f"tenant:{self.tenant.pk}:Records readers")
        self.editor_role.permissions.set(Permission.objects.filter(content_type__app_label__in=["SL_Records", "SL_Projects"]) | Permission.objects.filter(content_type__app_label="Platform_Core", codename="forward_workflow"))
        self.reader_role.permissions.set(Permission.objects.filter(content_type__app_label="SL_Records", codename="view_document"))
        for user, role in [(self.owner, self.editor_role), (self.reader, self.reader_role), (self.approver, self.reader_role)]:
            user.groups.add(role)
            OrganizationMembership.objects.create(user=user, tenant=self.tenant, branch=self.branch, is_active=True, is_default=True, active_role_group_name=role.name)
        OrganizationMembership.objects.create(user=self.foreign_user, tenant=self.foreign, is_default=True)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        for module in ["records", "projects"]:
            mocked = patch(f"Platform_API.modules.{module}.views.get_active_tenant_module_slugs", return_value={"records", "projects-tasks"})
            mocked.start()
            self.addCleanup(mocked.stop)
        self.sequence = 0

    def document(self, **values):
        self.sequence += 1
        document = Document.objects.create(**{
            "tenant": self.tenant, "reference": f"TEST/{self.sequence}", "title": f"Document {self.sequence}",
            "owner": self.owner, "created_by": self.owner, "branch": self.branch, **values,
        })
        return document

    def upload(self, document, body=None, **values):
        result = add_version(document, SimpleUploadedFile("policy.txt", body or f"Policy content for {document.pk}".encode(), content_type="text/plain"), self.owner, reason="Capture", **values)
        document.refresh_from_db()
        return result

    def action(self, document, action, **data):
        return self.client.post(f"/api/records/documents/{document.pk}/actions/{action}/", {"reason": "Records test", **data}, format="json")

    def workflow(self, document, mode="single", required=1):
        reviewers = Group.objects.create(name=f"tenant:{self.tenant.pk}:Reviewers")
        for user in [self.reader, self.approver]:
            user.groups.add(reviewers)
            OrganizationMembership.objects.filter(user=user, tenant=self.tenant).update(active_role_group_name=reviewers.name)
        workflow = WorkflowDefinition.objects.create(tenant=self.tenant, code="records-review", name="Records review", entity_type="document", status="published")
        WorkflowEntityBinding.objects.create(workflow=workflow, module_slug="records", entity_type="document", entity_label="Document", trigger_events=["submit"])
        node = WorkflowNodeDefinition.objects.create(workflow=workflow, code="review", name="Review", node_type="approval", is_initial=True, approval_group=reviewers, approval_mode=mode, required_approvals=required)
        response = self.client.post("/api/platform/workflows/forward/", {"module_slug": "records", "entity_type": "document", "entity_id": document.pk}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return WorkflowInboxItem.objects.get(entity_id=document.pk, module_slug="records"), node

    def decide(self, item, user, **data):
        self.client.force_authenticate(user)
        return self.client.post(f"/api/platform/workflows/inbox/{item.pk}/action/", {"decision": "approve", **data}, format="json")

    def test_metadata_templates_inherit_override_and_validate_standard_requirements(self):
        parent = DataClass.objects.create(tenant=self.tenant, code="parent", name="Parent", standard_requirements={"originator": True})
        child = DataClass.objects.create(tenant=self.tenant, code="child", name="Child", parent=parent)
        field = Descriptor.objects.create(tenant=self.tenant, code="value", name="Value", field_type="currency", is_global=True, validation={"min": 0, "max": 100})
        MetadataField.objects.create(tenant=self.tenant, data_class=parent, descriptor=field, required=True)
        document = self.document(data_class=child)
        self.assertEqual(template(child)[0]["code"], "value")
        with self.assertRaises(ValidationError):
            validate_metadata(document, complete=True)
        document.originator = "HR"
        with self.assertRaises(ValidationError):
            validate_metadata(document, complete=True)
        MetadataField.objects.create(tenant=self.tenant, data_class=child, descriptor=field, required=False)
        validate_metadata(document, complete=True)
        for bad in ["NaN", "Infinity", "-1", "101", True]:
            document.metadata = {"value": bad}
            with self.assertRaises(ValidationError):
                validate_metadata(document)

    def test_linked_vocabulary_and_conditional_fields(self):
        category = DataClass.objects.create(tenant=self.tenant, code="linked", name="Linked")
        parent = Descriptor.objects.create(tenant=self.tenant, code="department", name="Department", field_type="lookup", options=[{"value": "HR", "label": "HR"}, {"value": "IT", "label": "IT"}])
        child = Descriptor.objects.create(tenant=self.tenant, code="unit", name="Unit", field_type="lookup", parent=parent, options=[{"value": "payroll", "label": "Payroll", "parent_value": "HR"}])
        MetadataField.objects.create(tenant=self.tenant, data_class=category, descriptor=parent)
        MetadataField.objects.create(tenant=self.tenant, data_class=category, descriptor=child, required=True, condition={"department": "HR"})
        document = self.document(data_class=category, metadata={"department": "IT"})
        validate_metadata(document, complete=True)
        document.metadata = {"department": "HR"}
        with self.assertRaises(ValidationError):
            validate_metadata(document, complete=True)
        document.metadata = {"department": "IT", "unit": "payroll"}
        with self.assertRaises(ValidationError):
            validate_metadata(document)

    def test_config_rejects_foreign_relations_cycles_duplicates_and_code_changes(self):
        foreign = DataClass.objects.create(tenant=self.foreign, code="foreign", name="Foreign")
        response = self.client.post("/api/records/configuration/data-classes/", {"code": "bad", "name": "Bad", "parent": foreign.pk}, format="json")
        self.assertEqual(response.status_code, 400)
        parent = DataClass.objects.create(tenant=self.tenant, code="parent", name="Parent")
        child = DataClass.objects.create(tenant=self.tenant, code="child", name="Child", parent=parent)
        self.assertEqual(self.client.patch(f"/api/records/configuration/data-classes/{parent.pk}/", {"parent": child.pk}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/records/configuration/data-classes/", {"code": "parent", "name": "Duplicate"}, format="json").status_code, 400)
        descriptor = Descriptor.objects.create(tenant=self.tenant, code="permanent", name="Permanent")
        self.assertEqual(self.client.patch(f"/api/records/configuration/descriptors/{descriptor.pk}/", {"code": "changed"}, format="json").status_code, 400)

    def test_numbering_selects_specific_rules_and_rolls_over_without_collisions(self):
        NumberingSequence.objects.create(tenant=self.tenant, name="Generic", prefix="DOC")
        specific = NumberingSequence.objects.create(tenant=self.tenant, name="HR incoming", prefix="HR-IN", department="HR", direction="incoming", year=2025, next_number=999)
        with self.captureOnCommitCallbacks():
            first = next_reference(self.tenant, department="HR", direction="incoming")
            self.document(reference=first)
            second = next_reference(self.tenant, department="HR", direction="incoming")
        self.assertTrue(first.startswith(f"HR-IN/{timezone.localdate().year}/"))
        self.assertNotEqual(first, second)
        specific.refresh_from_db()
        self.assertEqual(specific.next_number, 3)

    def test_capture_and_registration_require_metadata_and_file(self):
        category = DataClass.objects.create(tenant=self.tenant, code="required", name="Required", standard_requirements={"department": True})
        response = self.client.post("/api/records/documents/", {"data": json.dumps({"title": "Captured", "data_class": category.pk}), "file": SimpleUploadedFile("first.txt", b"First version")}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        document = Document.objects.get(pk=response.data["id"])
        self.assertEqual(document.created_by, self.owner)
        self.assertEqual(self.action(document, "register").status_code, 400)
        document.department = "HR"
        document.save()
        self.assertEqual(self.action(document, "register").status_code, 200)
        document.refresh_from_db()
        self.assertIsNotNone(document.registered_at)
        self.assertEqual(document.record_status, "registered")

    def test_signed_replacement_preserves_previous_version_and_hash(self):
        document = self.document()
        previous = self.upload(document)
        signed = self.upload(document, b"Signed policy", is_signed=True)
        self.assertEqual(document.current_version, 2)
        self.assertTrue(previous.file.storage.exists(previous.file.name))
        self.assertTrue(signed.is_signed)
        self.assertNotEqual(previous.sha256, signed.sha256)
        with self.assertRaises(ProtectedError):
            document.delete()

    def test_duplicate_detection_and_private_storage(self):
        document = self.document()
        version = self.upload(document)
        self.assertFalse(str(version.file.path).startswith(str(Path(self.files.name) / "media")))
        with self.assertRaises(ValidationError):
            self.upload(document)
        other = self.document()
        with self.assertRaises(ValidationError):
            self.upload(other, f"Policy content for {document.pk}".encode())
        self.assertNotIn("file", self.client.get(f"/api/records/documents/{document.pk}/").data["versions"][0])
        self.assertEqual(self.client.get(f"/media/{version.file.name}").status_code, 404)

    def test_permissions_filter_search_facets_detail_download_and_tenants(self):
        visible = self.document(title="Findable policy")
        self.upload(visible, b"searchable-content")
        hidden = self.document(title="Secret policy", confidentiality="restricted")
        self.upload(hidden)
        self.document(tenant=self.foreign, title="Foreign policy")
        self.document(branch=self.other_branch, title="Other branch")
        self.client.force_authenticate(self.reader)
        response = self.client.get("/api/records/documents/?q=policy")
        self.assertEqual(response.data["count"], 1, response.data)
        self.assertEqual(sum(f["count"] for f in response.data["facets"]["confidentiality"]), 1)
        self.assertEqual(self.client.get(f"/api/records/documents/{hidden.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/records/documents/{hidden.pk}/versions/1/download/").status_code, 404)
        self.assertEqual(self.client.get("/api/records/documents/?q=searchable-content").data["count"], 1)

    def test_selected_active_role_cannot_borrow_other_role_configuration_permissions(self):
        self.reader.groups.add(self.editor_role)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.post("/api/records/configuration/data-classes/", {"name": "No", "code": "no"}, format="json").status_code, 403)

    def test_access_grants_enable_read_but_not_edit_without_editor_permission(self):
        document = self.document(confidentiality="restricted")
        self.assertEqual(self.action(document, "grant-access", user_id=self.reader.pk, can_edit=True).status_code, 200)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/").status_code, 200)
        self.assertEqual(self.action(document, "checkout").status_code, 403)

    def test_tampered_file_fails_integrity_check(self):
        document = self.document()
        version = self.upload(document)
        Path(version.file.path).write_bytes(b"Tampered")
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/versions/1/download/").status_code, 400)

    def test_checkout_conflict_and_optimistic_metadata_updates(self):
        document = self.document()
        self.upload(document)
        self.assertEqual(self.action(document, "checkout").status_code, 200)
        document.refresh_from_db()
        with self.assertRaises(ValidationError):
            add_version(document, SimpleUploadedFile("next.txt", b"New version"), self.reader, reason="Change")
        path = f"/api/records/documents/{document.pk}/"
        self.assertEqual(self.client.patch(path, {"title": "Changed", "reason": "Correction", "revision": document.revision - 1}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"title": "Changed", "reason": "Correction", "revision": document.revision}, format="json").status_code, 200)

    def test_reclassification_history_retains_previous_template_labels(self):
        old = DataClass.objects.create(tenant=self.tenant, code="old", name="Old")
        new = DataClass.objects.create(tenant=self.tenant, code="new", name="New")
        document = self.document(data_class=old)
        self.upload(document)
        response = self.client.patch(f"/api/records/documents/{document.pk}/", {"data_class": new.pk, "revision": document.revision, "reason": "New file plan"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(document.events.first().action, "reclassified")
        self.assertEqual(document.events.last().snapshot["data_class"], old.pk)

    def test_workflow_freezes_content_and_pins_approval_to_version(self):
        document = self.document()
        self.upload(document)
        item, _ = self.workflow(document)
        self.assertEqual(item.metadata["records_version"], 1)
        with self.assertRaises(ValidationError):
            self.upload(document, b"Cannot replace during review")
        self.assertTrue(visible_documents(self.reader).filter(pk=document.pk).exists())
        response = self.decide(item, self.reader)
        self.assertEqual(response.status_code, 200, response.data)
        document.refresh_from_db()
        self.assertEqual(document.workflow_status, "approved")
        self.assertEqual(document.versions.get(number=1).approval_status, "approved")
        self.client.force_authenticate(self.owner)
        self.upload(document, b"New content requiring another approval")
        self.assertEqual(document.workflow_status, "draft")

    def test_parallel_group_approval_requires_distinct_votes(self):
        document = self.document(confidentiality="restricted")
        self.upload(document)
        item, _ = self.workflow(document, "all_members")
        self.assertEqual(self.decide(item, self.reader).status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.status, "pending")
        self.assertEqual(self.decide(item, self.reader).status_code, 400)
        self.assertEqual(self.decide(item, self.approver).status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.status, "completed")

    def test_delegation_changes_approval_assignment_and_notifies(self):
        document = self.document()
        self.upload(document)
        item, _ = self.workflow(document)
        response = self.decide(item, self.reader, decision="delegate", user_id=self.owner.pk, comment="Custodian review")
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual(item.assigned_user, self.owner)
        self.assertIsNone(item.assigned_group)
        self.assertEqual(self.decide(item, self.approver).status_code, 403)
        self.assertEqual(self.decide(item, self.owner).status_code, 200)

    def test_record_declaration_retention_hold_and_two_officer_disposition(self):
        schedule = RetentionSchedule.objects.create(tenant=self.tenant, name="Expired", retention_days=0, final_action="dispose")
        document = self.document(retention_schedule=schedule)
        self.upload(document)
        self.assertEqual(self.action(document, "register").status_code, 200)
        self.assertEqual(self.action(document, "declare").status_code, 400)
        item, _ = self.workflow(document)
        self.assertEqual(self.decide(item, self.reader).status_code, 200)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.action(document, "declare").status_code, 200)
        document.refresh_from_db()
        self.assertEqual(document.retention_due, timezone.localdate())
        with self.assertRaises(ValidationError):
            self.upload(document, b"Cannot replace official record")
        self.assertEqual(self.action(document, "hold").status_code, 200)
        self.assertEqual(self.action(document, "request-disposition").status_code, 400)
        hold = document.legal_holds.get()
        self.assertEqual(self.action(document, "release-hold", hold_id=hold.pk).status_code, 200)
        self.assertEqual(self.action(document, "request-disposition").status_code, 200)
        self.assertEqual(self.action(document, "approve-disposition").status_code, 400)
        self.approver.groups.add(self.editor_role)
        OrganizationMembership.objects.filter(user=self.approver).update(active_role_group_name=self.editor_role.name)
        self.client.force_authenticate(self.approver)
        self.assertEqual(self.action(document, "approve-disposition").status_code, 200)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/versions/1/download/").status_code, 403)
        self.assertTrue(document.versions.exists())

    def test_registry_routes_grants_access_tracks_movement_and_overdue(self):
        document = self.document(confidentiality="confidential")
        response = self.client.post(f"/api/records/documents/{document.pk}/registry/", {"direction": "incoming", "assigned_to": self.reader.pk, "due_date": str(timezone.localdate() - timedelta(days=1)), "reason": "Action required"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(DocumentAccess.objects.filter(document=document, user=self.reader).exists())
        self.assertTrue(SystemNotification.objects.filter(recipient=self.reader).exists())
        self.assertEqual(document.events.first().snapshot["registry"]["assigned_to"], self.reader.pk)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/documents/?overdue=true").data["count"], 1)

    def test_saved_searches_are_personal_and_reapply_permissions(self):
        self.client.post("/api/records/saved-searches/", {"name": "Policies", "filters": {"q": "policy"}}, format="json")
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/saved-searches/").data, [])
        self.assertEqual(self.client.get("/api/records/documents/?date_from=nonsense").status_code, 400)

    def test_project_upload_uses_one_private_file_and_unlink_preserves_repository(self):
        project = Project.objects.create(tenant=self.tenant, branch=self.branch, code="PRJ", name="Implementation", created_by=self.owner)
        response = self.client.post(f"/api/projects/projects/{project.pk}/documents/", {"file": SimpleUploadedFile("plan.txt", b"Project plan")}, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        attachment = ProjectDocument.objects.get(pk=response.data["id"])
        self.assertTrue(attachment.repository_document_id)
        version = attachment.repository_document.versions.get()
        self.assertEqual(attachment.file.name, version.file.name)
        preview_url = f"/api/projects/projects/{project.pk}/document-preview/project/{attachment.pk}/"
        preview = self.client.get(preview_url)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["text"], "Project plan")
        download = self.client.get(preview_url + "?download=1")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), b"Project plan")
        self.foreign_user.user_permissions.add(Permission.objects.get(content_type__app_label="SL_Projects", codename="view_project"))
        self.client.force_authenticate(self.foreign_user)
        self.assertEqual(self.client.get(preview_url).status_code, 404)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(f"/api/projects/projects/{project.pk}/documents/{attachment.pk}/").status_code, 204)
        self.assertTrue(version.file.storage.exists(version.file.name))
        self.assertTrue(Document.objects.filter(pk=version.document_id).exists())

    def test_project_context_is_not_exposed_to_unrelated_repository_readers(self):
        project = Project.objects.create(tenant=self.tenant, branch=self.branch, code="PRJ", name="Private project", created_by=self.owner)
        document = self.document(project_access_only=True)
        DocumentLink.objects.create(document=document, project=project)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/").status_code, 404)

    def test_legacy_adoption_preview_and_apply_are_idempotent(self):
        project = Project.objects.create(tenant=self.tenant, branch=self.branch, code="OLD", name="Existing", created_by=self.owner)
        attachment = ProjectDocument.objects.create(project=project, uploaded_by=self.owner, file=SimpleUploadedFile("old.txt", b"Existing file"), original_name="old.txt", size_bytes=13)
        public_path = Path(attachment.file.path)
        call_command("adopt_project_documents", tenant=self.tenant.code, stdout=io.StringIO())
        attachment.refresh_from_db()
        self.assertIsNone(attachment.repository_document_id)
        with self.captureOnCommitCallbacks(execute=True):
            call_command("adopt_project_documents", tenant=self.tenant.code, apply=True, stdout=io.StringIO())
        attachment.refresh_from_db()
        self.assertIsNotNone(attachment.repository_document_id)
        self.assertFalse(public_path.exists())
        call_command("adopt_project_documents", tenant=self.tenant.code, apply=True, stdout=io.StringIO())
        self.assertEqual(Document.objects.count(), 1)

    def test_text_indexing_and_daily_reminders_are_idempotent(self):
        from SL_Records.indexing import extract_version
        from SL_Records.tasks import send_records_reminders
        document = self.document(review_date=timezone.localdate())
        version = self.upload(document)
        self.assertEqual(extract_version(version), "complete")
        self.assertEqual(send_records_reminders(), 1)
        self.assertEqual(send_records_reminders(), 0)

    def test_private_files_use_private_backup_namespace(self):
        from Platform_Core.backup_service import _write_media_files
        document = self.document()
        version = self.upload(document)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            names = _write_media_files(archive, DocumentVersion, [version.pk])
        self.assertEqual(names, [f"private_records/{version.file.name}"])

    def test_seed_templates_can_be_rerun_without_overwriting_customization(self):
        call_command("seed_records", tenant=self.tenant.code, stdout=io.StringIO())
        count = DataClass.objects.count()
        DataClass.objects.filter(code="contracts").update(name="Custom contracts")
        call_command("seed_records", tenant=self.tenant.code, stdout=io.StringIO())
        self.assertEqual(DataClass.objects.count(), count)
        self.assertEqual(DataClass.objects.get(code="contracts").name, "Custom contracts")

    def test_capture_correspondence_selects_direction_numbering_and_register(self):
        NumberingSequence.objects.create(tenant=self.tenant, name="Incoming", prefix="IN", direction="incoming")
        response = self.client.post("/api/records/documents/", {"title": "Received letter", "direction": "incoming"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        document = Document.objects.get(pk=response.data["id"])
        self.assertTrue(document.reference.startswith("IN/"))
        self.assertEqual(document.registry.direction, "incoming")
        response = self.client.post("/api/records/documents/", {"title": "Bad direction", "direction": ["incoming"]}, format="json")
        self.assertEqual(response.status_code, 400, response.data)

    def test_metadata_text_filter_supports_numeric_values_and_project_task_context(self):
        document = self.document(metadata={"contract_value": 1200})
        self.assertEqual(self.client.get("/api/records/documents/?metadata.contract_value=1200").data["count"], 1)
        project = Project.objects.create(tenant=self.tenant, branch=self.branch, code="CONTEXT", name="Project", created_by=self.owner)
        task = ProjectTask.objects.create(tenant=self.tenant, branch=self.branch, project=project, number="CONTEXT", title="Task")
        DocumentLink.objects.create(document=document, task=task)
        with patch("Platform_Core.platform.get_active_tenant_module_slugs", return_value={"records", "projects-tasks"}):
            self.assertEqual(self.client.get(f"/api/records/documents/?project={project.pk}").data["count"], 1)

    def test_declaration_freezes_template_and_retention_policy(self):
        schedule = RetentionSchedule.objects.create(tenant=self.tenant, name="Preserve", retention_days=0, final_action="archive")
        category = DataClass.objects.create(tenant=self.tenant, code="preserve", name="Preserve")
        descriptor = Descriptor.objects.create(tenant=self.tenant, code="label", name="Original label")
        MetadataField.objects.create(tenant=self.tenant, data_class=category, descriptor=descriptor)
        document = self.document(retention_schedule=schedule, data_class=category, metadata={"label": "Recorded value"})
        self.upload(document)
        self.assertEqual(self.action(document, "register").status_code, 200)
        item, _ = self.workflow(document)
        self.assertEqual(self.decide(item, self.reader).status_code, 200)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.action(document, "declare").status_code, 200)
        descriptor.name = "Changed later"
        descriptor.save()
        schedule.final_action = "dispose"
        schedule.save()
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/").data["template"][0]["name"], "Original label")
        self.assertEqual(self.action(document, "request-disposition").status_code, 400)

    def test_document_content_is_not_copied_to_general_audit_logs(self):
        from Platform_Core.models import AuditEventLog
        marker = "confidential-content-marker"
        document = self.document(description=marker)
        self.upload(document, marker.encode())
        general = list(AuditEventLog.objects.filter(model_label__startswith="SL_Records.").values("metadata", "changes", "current_values", "previous_values"))
        self.assertTrue(general)
        self.assertNotIn(marker, json.dumps(general))
        self.assertIn(marker, json.dumps(document.events.first().snapshot))

    def test_ocr_failures_are_recoverable_without_disclosing_parser_errors(self):
        from SL_Records.indexing import extract_version
        document = self.document()
        version = add_version(document, SimpleUploadedFile("unreadable.pdf", b"Invalid PDF content"), self.owner, reason="Capture scan")
        self.assertEqual(extract_version(version), "failed")
        version.refresh_from_db()
        self.assertEqual(version.extraction_status, "failed")
        self.assertEqual(version.extracted_text, "")

    def test_registry_report_respects_access_and_escapes_csv_formulas(self):
        import csv
        document = self.document(title="=HYPERLINK(example)")
        RegistryEntry.objects.create(document=document, direction="incoming", due_date=timezone.localdate()-timedelta(days=1))
        hidden = self.document(confidentiality="restricted")
        RegistryEntry.objects.create(document=hidden, direction="outgoing")
        self.client.force_authenticate(self.reader)
        summary = self.client.get("/api/records/reports/registry/")
        self.assertEqual(summary.status_code, 200, summary.data)
        self.assertEqual(summary.data["summary"]["total"], 1)
        self.assertEqual(summary.data["summary"]["overdue"], 1)
        response = self.client.get("/api/records/reports/registry/?download=csv")
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1][1].startswith("'="))
