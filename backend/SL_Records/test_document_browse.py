from datetime import timedelta

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from SL_Records.models import Document, DocumentAccess, LegalHold
from SL_Records import tests as fixtures


class DocumentBrowseTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def browse(self, **params):
        return self.client.get("/api/records/documents/browse/", params)

    def test_forward_browse_handles_tied_timestamps_without_counts_or_duplicate_rows(self):
        docs = [self.document() for _ in range(7)]
        timestamp = timezone.now() - timedelta(days=1)
        Document.objects.filter(pk__in=[doc.pk for doc in docs]).update(created_at=timestamp)
        LegalHold.objects.create(document=docs[-1], reason="Litigation", placed_by=self.owner)
        with CaptureQueriesContext(connection) as queries:
            response = self.browse(page_size=3)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(set(response.data), {"results", "next_cursor", "has_more"})
        self.assertTrue(response.data["results"][0]["legal_hold"])
        self.assertFalse(any("COUNT(" in query["sql"].upper() for query in queries.captured_queries))
        seen = []
        while True:
            seen += [row["id"] for row in response.data["results"]]
            if not response.data["has_more"]:
                self.assertIsNone(response.data["next_cursor"])
                break
            response = self.browse(page_size=3, cursor=response.data["next_cursor"])
            self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(seen, sorted([doc.pk for doc in docs], reverse=True))

    def test_filter_and_tenant_user_binding_are_enforced(self):
        docs = [self.document(record_status="draft") for _ in range(3)]
        self.document(record_status="record")
        response = self.browse(page_size=1, record_status="draft")
        token = response.data["next_cursor"]
        self.assertIsNotNone(token)
        self.assertEqual(self.browse(page_size=1, cursor=token, record_status="record").status_code, 400)
        self.assertEqual(self.browse(cursor=token + "tampered", record_status="draft").status_code, 400)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.browse(cursor=token, record_status="draft").status_code, 400)
        self.assertEqual(self.browse(page_size=101).status_code, 400)

    def test_visibility_and_access_revocation_apply_on_each_page(self):
        document = self.document(owner=self.owner, confidentiality="restricted")
        self.document(owner=self.owner, confidentiality="internal")
        DocumentAccess.objects.create(document=document, user=self.reader)
        self.client.force_authenticate(self.reader)
        first = self.browse(page_size=1)
        self.assertTrue(first.data["has_more"])
        DocumentAccess.objects.filter(document=document, user=self.reader).delete()
        next_page = self.browse(page_size=1, cursor=first.data["next_cursor"])
        self.assertEqual(next_page.status_code, 200)
        self.assertNotIn(document.pk, [row["id"] for row in next_page.data["results"]])

    def test_current_list_preserves_holds_and_related_documents(self):
        first = self.document()
        second = self.document()
        first.related_documents.add(second)
        LegalHold.objects.create(document=first, reason="Hold", placed_by=self.owner)
        response = self.client.get("/api/records/documents/")
        self.assertEqual(response.status_code, 200, response.data)
        row = next(row for row in response.data["results"] if row["id"] == first.pk)
        self.assertTrue(row["legal_hold"])
        self.assertIn(second.pk, row["related_documents"])
