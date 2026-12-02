from django.test import TestCase
from SL_Records import tests as fixtures
from SL_Records.models import LegalHold


class TextEditorTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document
    upload = fixtures.RecordsTests.upload

    def test_save_preserves_version_and_detects_conflicts(self):
        document = self.document(workflow_status='approved')
        self.upload(document, b'Original content')
        document.refresh_from_db()
        document.workflow_status = 'approved'
        document.save()
        url = f'/api/records/documents/{document.pk}/text-editor/'
        opened = self.client.get(url)
        self.assertEqual(opened.status_code, 200, opened.data)
        self.assertEqual(opened.data['content'], 'Original content')
        data = {**opened.data, 'content': 'Updated content', 'reason': 'Edit memo'}
        saved = self.client.post(url, data, format='json')
        self.assertEqual(saved.status_code, 201, saved.data)
        document.refresh_from_db()
        self.assertEqual(document.current_version, 2)
        self.assertEqual(document.workflow_status, 'draft')
        self.assertEqual(document.versions.get(number=1).extracted_text, 'Original content')
        self.assertEqual(document.versions.get(number=2).extracted_text, 'Updated content')
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        self.assertEqual(document.events.filter(action='version_added').count(), 2)

    def test_protection_is_rechecked_at_save(self):
        document = self.document()
        self.upload(document)
        url = f'/api/records/documents/{document.pk}/text-editor/'
        snapshot = self.client.get(url).data
        data = {**snapshot, 'content': 'Changed', 'reason': 'Revise'}
        LegalHold.objects.create(document=document, reason='Hold', placed_by=self.owner)
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        document.legal_holds.all().delete()
        document.workflow_status = 'in_progress'
        document.save()
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        document.workflow_status = 'draft'
        document.checked_out_by = self.owner
        document.save()
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        self.client.force_authenticate(self.reader)
        self.assertIn(self.client.get(url).status_code, (403, 404))
