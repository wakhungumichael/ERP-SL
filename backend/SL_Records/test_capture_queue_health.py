from django.test import TestCase
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext

from SL_Records import tests as fixtures
from SL_Records.models import DocumentAccess, DocumentVersion


class CaptureQueueHealthTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def add_version(self, document, number, status):
        return DocumentVersion.objects.create(document=document, number=number, file="private/example", original_name="file.txt", size_bytes=1, sha256="0" * 64, change_reason="test", uploaded_by=self.owner, extraction_status=status)

    def test_indicators_are_scoped_to_tenant_and_ignore_disposed_documents(self):
        path = "/api/records/capture-queue-health/"
        foreign = self.document(tenant=self.foreign)
        self.add_version(foreign, 1, "failed")
        disposed = self.document(record_status="disposed")
        self.add_version(disposed, 1, "partial")
        own = self.document()
        self.add_version(own, 1, "pending")
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"waiting": True, "needs_attention": False, "partially_searchable": False})
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.add_version(own, 2, "failed")
        self.add_version(own, 3, "partial")
        self.assertEqual(self.client.get(path).data, {"waiting": True, "needs_attention": True, "partially_searchable": True})

    def test_queue_health_requires_configuration_permission(self):
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/capture-queue-health/").status_code, 403)

    def test_queue_is_bounded_scoped_and_cursor_is_bound_to_user_and_status(self):
        own = self.document()
        versions = [self.add_version(own, number, "failed") for number in range(1, 28)]
        self.add_version(self.document(tenant=self.foreign), 1, "failed")
        self.add_version(self.document(record_status="disposed"), 1, "failed")
        with CaptureQueriesContext(connection) as queries:
            first = self.client.get("/api/records/capture-queue/")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(len(first.data["results"]), 25)
        self.assertTrue(first.data["has_more"])
        self.assertFalse(any("COUNT(" in query["sql"].upper() for query in queries.captured_queries))
        token = first.data["next_cursor"]
        second = self.client.get("/api/records/capture-queue/", {"cursor": token})
        self.assertEqual([row["id"] for row in second.data["results"]], [version.pk for version in versions[25:]])
        self.assertFalse(second.data["has_more"])
        self.assertEqual(self.client.get("/api/records/capture-queue/", {"cursor": token, "status": "pending"}).status_code, 400)
        self.assertEqual(self.client.get("/api/records/capture-queue/", {"cursor": token + "x"}).status_code, 400)
        self.assertEqual(self.client.get("/api/records/capture-queue/", {"status": "complete"}).status_code, 400)
        self.reader_role.permissions.add(Permission.objects.get(content_type__app_label="SL_Records", codename="manage_record_configuration"))
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get("/api/records/capture-queue/", {"cursor": token}).status_code, 400)

    def test_queue_rechecks_document_visibility_and_requires_both_permissions(self):
        restricted = self.document(confidentiality="restricted")
        self.add_version(restricted, 1, "failed")
        classified = self.document(role_restricted=True)
        self.add_version(classified, 1, "failed")
        DocumentAccess.objects.create(document=classified, user=self.reader)
        self.reader_role.permissions.add(Permission.objects.get(content_type__app_label="SL_Records", codename="manage_record_configuration"))
        self.client.force_authenticate(self.reader)
        path = "/api/records/capture-queue/"
        self.assertEqual(self.client.get(path).data["results"], [])
        DocumentAccess.objects.create(document=restricted, user=self.reader)
        self.assertEqual(len(self.client.get(path).data["results"]), 1)
        DocumentAccess.objects.filter(document=restricted, user=self.reader).delete()
        self.assertEqual(self.client.get(path).data["results"], [])
        self.reader_role.permissions.remove(Permission.objects.get(content_type__app_label="SL_Records", codename="view_document"))
        self.assertEqual(self.client.get(path).status_code, 403)
