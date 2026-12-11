from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from SL_Records import tests as fixtures
from SL_Records.models import DocumentAccess, DocumentEvent, DocumentLink, DocumentVersion, LegalHold


class DocumentHistoryBrowseTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def test_event_pages_handle_equal_timestamps_without_duplicates(self):
        document = self.document()
        events = [DocumentEvent.objects.create(document=document, actor=self.owner, action="captured", snapshot={"sequence": index}) for index in range(7)]
        DocumentEvent.objects.filter(pk__in=[event.pk for event in events]).update(created_at=timezone.now() - timedelta(days=1))
        path = f"/api/records/documents/{document.pk}/history/events/"
        response = self.client.get(path, {"page_size": 3})
        seen = []
        while True:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertLessEqual(len(response.data["results"]), 3)
            seen.extend(item["id"] for item in response.data["results"])
            if not response.data["has_more"]:
                self.assertIsNone(response.data["next_cursor"])
                self.assertIsNone(response.data["previous_snapshot"])
                break
            self.assertEqual(response.data["previous_snapshot"], {"sequence": response.data["results"][-1]["snapshot"]["sequence"] - 1})
            response = self.client.get(path, {"page_size": 3, "cursor": response.data["next_cursor"]})
        self.assertEqual(seen, sorted([event.pk for event in events], reverse=True))

    def test_versions_and_cursor_scope_and_visibility(self):
        document = self.document(confidentiality="restricted")
        other = self.document()
        for number in range(1, 5):
            DocumentVersion.objects.create(document=document, number=number, file="private/example", original_name="file.txt", size_bytes=1, sha256="0" * 64, change_reason="test", uploaded_by=self.owner)
        path = f"/api/records/documents/{document.pk}/history/versions/"
        DocumentAccess.objects.create(document=document, user=self.reader)
        self.client.force_authenticate(self.reader)
        first = self.client.get(path, {"page_size": 2})
        self.assertEqual(first.status_code, 200)
        self.assertEqual([item["number"] for item in first.data["results"]], [4, 3])
        token = first.data["next_cursor"]
        second = self.client.get(path, {"page_size": 2, "cursor": token})
        self.assertEqual([item["number"] for item in second.data["results"]], [2, 1])
        self.assertFalse(second.data["has_more"])
        self.assertEqual(self.client.get(path, {"cursor": token + "tampered"}).status_code, 400)
        self.assertEqual(self.client.get(f"/api/records/documents/{other.pk}/history/versions/", {"cursor": token}).status_code, 400)
        self.assertEqual(self.client.get(f"/api/records/documents/{document.pk}/history/events/", {"cursor": token}).status_code, 400)
        self.assertEqual(self.client.get(path, {"page_size": 101}).status_code, 400)
        metadata_path = f"/api/records/documents/{document.pk}/history/versions/2/"
        self.assertEqual(self.client.get(metadata_path).data["number"], 2)
        DocumentAccess.objects.filter(document=document, user=self.reader).delete()
        self.assertEqual(self.client.get(path, {"cursor": token}).status_code, 404)
        self.assertEqual(self.client.get(metadata_path).status_code, 404)

    def test_quick_inspector_summary_bounds_versions_and_finds_approval_events(self):
        document = self.document()
        for number in range(1, 9):
            DocumentVersion.objects.create(document=document, number=number, file="private/example", original_name="file.txt", size_bytes=1, sha256="0" * 64, change_reason="test", uploaded_by=self.owner)
        document.current_version = 8
        document.save(update_fields=["current_version"])
        workflow = DocumentEvent.objects.create(document=document, actor=self.owner, action="workflow_approved")
        for _ in range(9):
            DocumentEvent.objects.create(document=document, actor=self.owner, action="metadata_changed")
        path = f"/api/records/documents/{document.pk}/"
        summary = self.client.get(path, {"summary": "true"})
        self.assertEqual(summary.status_code, 200)
        self.assertEqual([v["number"] for v in summary.data["versions"]], [8, 7, 6, 5, 4])
        self.assertEqual([event["id"] for event in summary.data["events"]], [workflow.pk])
        full = self.client.get(path)
        self.assertEqual(len(full.data["versions"]), 8)
        self.assertEqual(len(full.data["events"]), 10)
        without_events = self.client.get(path, {"exclude_events": "true"})
        self.assertEqual(without_events.data["events"], [])
        self.assertEqual(len(without_events.data["versions"]), 8)
        recent = self.client.get(path, {"exclude_events": "true", "recent_versions": "true"})
        self.assertEqual([version["number"] for version in recent.data["versions"]], [8, 7])

    def test_quick_inspector_bounds_related_lists_without_changing_full_detail(self):
        document = self.document()
        related = [self.document() for _ in range(7)]
        hidden = self.document(owner=self.reader, confidentiality="restricted")
        document.related_documents.add(*related, hidden)
        for index in range(7):
            LegalHold.objects.create(document=document, reason=f"Hold {index}", placed_by=self.owner)
        DocumentAccess.objects.create(document=document, user=self.reader)
        DocumentLink.objects.create(document=document, purpose="Related work")
        path = f"/api/records/documents/{document.pk}/"
        summary = self.client.get(path, {"summary": "true"})
        self.assertEqual(summary.status_code, 200, summary.data)
        self.assertTrue(summary.data["legal_hold"])
        self.assertEqual(len(summary.data["holds"]), 5)
        self.assertEqual(len(summary.data["related_document_labels"]), 5)
        self.assertNotIn(hidden.pk, [item["id"] for item in summary.data["related_document_labels"]])
        self.assertNotIn("related_documents", summary.data)
        self.assertEqual(summary.data["access"], [])
        self.assertEqual(summary.data["links"], [])
        full = self.client.get(path)
        self.assertEqual(len(full.data["holds"]), 7)
        self.assertEqual(len(full.data["related_documents"]), 7)
        self.assertNotIn(hidden.pk, full.data["related_documents"])
        self.assertEqual(len(full.data["related_document_labels"]), 7)
        self.assertEqual(len(full.data["access"]), 1)
        self.assertEqual(len(full.data["links"]), 1)
