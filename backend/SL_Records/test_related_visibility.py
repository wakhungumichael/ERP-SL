import io
import json
import zipfile
from unittest.mock import patch

from django.test import TestCase
from Platform_Core.models import WorkflowInboxItem

from SL_Records import tests as fixtures
from SL_Records.models import DocumentAccess, DocumentEvent, DocumentLink, RegistryEntry
from SL_Projects.models import Project, ProjectTask
from django.contrib.auth.models import Permission


class RelatedDocumentVisibilityTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def test_lists_details_and_history_hide_inaccessible_references_and_recheck_access(self):
        record = self.document()
        visible = self.document()
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        record.related_documents.add(visible, hidden)
        record.parent = hidden
        record.save(update_fields=["parent"])
        for _ in range(2):
            DocumentEvent.objects.create(document=record, actor=self.owner, action="metadata_changed", snapshot={"related_documents": [visible.pk, hidden.pk], "parent": hidden.pk})

        detail = self.client.get(f"/api/records/documents/{record.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["related_documents"], [visible.pk])
        self.assertIsNone(detail.data["parent"])
        self.assertEqual(detail.data["events"][0]["snapshot"]["related_documents"], [visible.pk])
        self.assertIsNone(detail.data["events"][0]["snapshot"]["parent"])
        for path in ["/api/records/documents/", "/api/records/documents/browse/"]:
            row = next(row for row in self.client.get(path).data["results"] if row["id"] == record.pk)
            self.assertEqual(row["related_documents"], [visible.pk])
            self.assertIsNone(row["parent"])
        history = self.client.get(f"/api/records/documents/{record.pk}/history/events/", {"page_size": 1})
        self.assertEqual(history.data["results"][0]["snapshot"]["related_documents"], [visible.pk])
        self.assertEqual(history.data["previous_snapshot"]["related_documents"], [visible.pk])
        self.assertIsNone(history.data["previous_snapshot"]["parent"])
        DocumentAccess.objects.create(document=hidden, user=self.owner)
        detail = self.client.get(f"/api/records/documents/{record.pk}/")
        self.assertCountEqual(detail.data["related_documents"], [visible.pk, hidden.pk])
        self.assertEqual(detail.data["parent"], hidden.pk)
        DocumentAccess.objects.filter(document=hidden, user=self.owner).delete()
        self.assertEqual(self.client.get(f"/api/records/documents/{record.pk}/").data["related_documents"], [visible.pk])

    def test_editing_visible_relations_preserves_hidden_links_and_parent(self):
        record = self.document()
        visible = self.document()
        replacement = self.document()
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        record.related_documents.add(visible, hidden)
        record.parent = hidden
        record.save(update_fields=["parent"])
        response = self.client.patch(f"/api/records/documents/{record.pk}/", {"revision": record.revision, "reason": "Update links", "related_documents": [replacement.pk], "parent": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["related_documents"], [replacement.pk])
        record.refresh_from_db()
        self.assertCountEqual(record.related_documents.values_list("pk", flat=True), [replacement.pk, hidden.pk])
        self.assertEqual(record.parent_id, hidden.pk)

    def test_evidence_exports_filter_references_without_altering_stored_audit(self):
        record = self.document()
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        event = DocumentEvent.objects.create(document=record, actor=self.owner, action="hold", snapshot={"related_documents": [hidden.pk], "parent": hidden.pk, "registry": {"response_document": hidden.pk}})
        report = self.client.get(f"/api/records/documents/{record.pk}/disposition-report/")
        self.assertEqual(report.status_code, 200)
        snapshot = json.loads(report.content)["events"][0]["snapshot"]
        self.assertEqual(snapshot["related_documents"], [])
        self.assertIsNone(snapshot["parent"])
        self.assertIsNone(snapshot["registry"]["response_document"])
        package = self.client.get(f"/api/records/documents/{record.pk}/preservation-package/")
        self.assertEqual(package.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(b"".join(package.streaming_content))) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["events"][0]["snapshot"]["related_documents"], [])
        self.assertIsNone(manifest["events"][0]["snapshot"]["parent"])
        self.assertIsNone(manifest["events"][0]["snapshot"]["registry"]["response_document"])
        self.assertIn("limited to the exporter's current access", manifest["note"])
        event.refresh_from_db()
        self.assertEqual(event.snapshot["related_documents"], [hidden.pk])
        self.assertEqual(event.snapshot["registry"]["response_document"], hidden.pk)

    def test_correspondence_response_respects_access_and_survives_unrelated_edits(self):
        record = self.document()
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        entry = RegistryEntry.objects.create(document=record, direction="incoming", response_document=hidden)
        path = f"/api/records/documents/{record.pk}/"
        self.assertIsNone(self.client.get(path).data["registry"]["response_document"])
        for endpoint in ["/api/records/documents/", "/api/records/documents/browse/"]:
            row = next(row for row in self.client.get(endpoint).data["results"] if row["id"] == record.pk)
            self.assertIsNone(row["registry"]["response_document"])
        response = self.client.post(path + "registry/", {"reason": "Route correspondence", "direction": "incoming", "response_document": None}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["response_document"])
        entry.refresh_from_db()
        self.assertEqual(entry.response_document_id, hidden.pk)
        DocumentAccess.objects.create(document=hidden, user=self.owner)
        self.assertEqual(self.client.get(path).data["registry"]["response_document"], hidden.pk)
        DocumentAccess.objects.filter(document=hidden, user=self.owner).delete()
        self.assertIsNone(self.client.get(path).data["registry"]["response_document"])

    def test_document_review_ignores_other_workflow_entity_types(self):
        record = self.document()
        review = WorkflowInboxItem.objects.create(tenant=self.tenant, module_slug="records", entity_type="document", entity_id=record.pk, title="Document review", assigned_user=self.owner)
        WorkflowInboxItem.objects.create(tenant=self.tenant, module_slug="records", entity_type="other_entity", entity_id=record.pk, title="Other review", assigned_user=self.owner)
        with patch("Platform_API.modules.platform.views._workflow_actor_can_view", return_value=True):
            self.assertEqual(self.client.get(f"/api/records/documents/{record.pk}/").data["review_id"], review.pk)

    def test_linked_work_is_scoped_in_detail_history_and_unlink(self):
        record = self.document()
        visible = Project.objects.create(tenant=self.tenant, branch=self.branch, code="V", name="Visible project", owner=self.owner)
        hidden = Project.objects.create(tenant=self.tenant, branch=self.other_branch, code="H", name="Hidden project", owner=self.reader)
        visible_link = DocumentLink.objects.create(document=record, project=visible, purpose="Visible work")
        hidden_link = DocumentLink.objects.create(document=record, project=hidden, purpose="Confidential purpose")
        event = DocumentEvent.objects.create(document=record, actor=self.owner, action="hold", snapshot={"links": [{"project_id": visible.pk, "purpose": "Visible work"}, {"project_id": hidden.pk, "purpose": "Confidential purpose"}]})
        path = f"/api/records/documents/{record.pk}/"
        with patch("Platform_Core.platform.get_active_tenant_module_slugs", return_value={"records", "projects-tasks"}):
            detail = self.client.get(path)
            self.assertEqual([link["id"] for link in detail.data["links"]], [visible_link.pk])
            self.assertEqual(detail.data["events"][0]["snapshot"]["links"], [{"project_id": visible.pk, "purpose": "Visible work"}])
            history = self.client.get(path + "history/events/")
            self.assertEqual(history.data["results"][0]["snapshot"]["links"], [{"project_id": visible.pk, "purpose": "Visible work"}])
            report = json.loads(self.client.get(path + "disposition-report/").content)
            self.assertEqual(report["events"][0]["snapshot"]["links"], [{"project_id": visible.pk, "purpose": "Visible work"}])
            package = self.client.get(path + "preservation-package/")
            with zipfile.ZipFile(io.BytesIO(b"".join(package.streaming_content))) as archive:
                manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["events"][0]["snapshot"]["links"], [{"project_id": visible.pk, "purpose": "Visible work"}])
            self.assertEqual(self.client.delete(path + f"links/{hidden_link.pk}/").status_code, 403)
            self.assertTrue(DocumentLink.objects.filter(pk=hidden_link.pk).exists())
        with patch("Platform_Core.platform.get_active_tenant_module_slugs", return_value={"records"}):
            self.assertEqual(self.client.get(path).data["links"], [])
        event.refresh_from_db()
        self.assertEqual(len(event.snapshot["links"]), 2)

    def test_work_filters_do_not_disclose_hidden_links_or_inaccessible_items(self):
        visible_record = self.document()
        hidden_link_record = self.document()
        foreign_record = self.document()
        visible = Project.objects.create(tenant=self.tenant, branch=self.branch, code="V", name="Visible project", owner=self.owner)
        hidden = Project.objects.create(tenant=self.tenant, branch=self.other_branch, code="H", name="Hidden project", owner=self.reader)
        hidden_task = ProjectTask.objects.create(tenant=self.tenant, branch=self.other_branch, project=visible, number="T-1", title="Hidden task")
        DocumentLink.objects.create(document=visible_record, project=visible)
        DocumentLink.objects.create(document=hidden_link_record, project=visible, task=hidden_task)
        DocumentLink.objects.create(document=foreign_record, project=hidden)
        for record in (visible_record, hidden_link_record, foreign_record):
            RegistryEntry.objects.create(document=record, direction="incoming")
        with patch("Platform_Core.platform.get_active_tenant_module_slugs", return_value={"records", "projects-tasks"}):
            for path in ("/api/records/documents/", "/api/records/documents/browse/"):
                response = self.client.get(path, {"project": visible.pk})
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual([row["id"] for row in response.data["results"]], [visible_record.pk])
                self.assertEqual(self.client.get(path, {"project": hidden.pk}).data["results"], [])
                self.assertEqual(self.client.get(path, {"task": hidden_task.pk}).data["results"], [])
            exported = self.client.get("/api/records/reports/registry/", {"project": visible.pk, "download": "csv"})
            self.assertEqual(exported.status_code, 200)
            self.assertIn(visible_record.reference, exported.content.decode())
            self.assertNotIn(hidden_link_record.reference, exported.content.decode())
            self.editor_role.permissions.remove(Permission.objects.get(content_type__app_label="SL_Projects", codename="view_project"))
            self.assertEqual(self.client.get("/api/records/documents/", {"project": visible.pk}).data["results"], [])
