from io import BytesIO
import zipfile
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError
from SL_Records import tests as fixtures
from SL_Records.collaborative_sessions import join_office_session, commit_office_session
from SL_Records.models import DocumentAccess, LegalHold
from SL_Records.services import add_version


class CollaborativeSessionTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def office_file(self, content):
        result = BytesIO()
        with zipfile.ZipFile(result, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('word/document.xml', content)
        return result.getvalue()

    def test_two_authorized_editors_join_same_version_bound_session(self):
        document = self.document()
        add_version(document, SimpleUploadedFile('memo.docx', b'original content'), self.owner, reason='Capture')
        self.reader_role.permissions.add(Permission.objects.get(content_type__app_label='SL_Records', codename='change_document'))
        DocumentAccess.objects.create(document=document, user=self.reader, can_edit=True)
        first, created = join_office_session(document.pk, self.owner)
        second, joined_as_new = join_office_session(document.pk, self.reader)
        self.assertTrue(created)
        self.assertFalse(joined_as_new)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(set(second.participants.values_list('pk', flat=True)), {self.owner.pk, self.reader.pk})
        document.refresh_from_db()
        self.assertEqual(document.checked_out_by_id, self.owner.pk)
        self.assertEqual(first.version, document.current_version)

    def test_permission_hold_and_stale_checkout_are_rechecked(self):
        document = self.document()
        add_version(document, SimpleUploadedFile('memo.docx', b'original content'), self.owner, reason='Capture')
        with self.assertRaises(PermissionDenied):
            join_office_session(document.pk, self.reader)
        hold = LegalHold.objects.create(document=document, placed_by=self.owner, reason='Preserve')
        with self.assertRaises(ValidationError):
            join_office_session(document.pk, self.owner)
        hold.delete()
        session, _ = join_office_session(document.pk, self.owner)
        document.refresh_from_db()
        document.revision += 1
        document.save(update_fields=['revision'])
        with self.assertRaises(ValidationError):
            join_office_session(document.pk, self.owner)
        self.assertEqual(session.participants.count(), 1)

    def test_commit_rechecks_hold_preserves_original_and_is_idempotent(self):
        document = self.document()
        original = self.office_file('original')
        updated = self.office_file('updated')
        add_version(document, SimpleUploadedFile('memo.docx', original), self.owner, reason='Capture')
        session, _ = join_office_session(document.pk, self.owner)
        hold = LegalHold.objects.create(document=document, placed_by=self.owner, reason='Preserve')
        with self.assertRaises(ValidationError):
            commit_office_session(session.pk, self.owner, updated, 'Revise memo')
        hold.delete()
        with self.assertRaises(ValidationError):
            commit_office_session(session.pk, self.owner, b'not an office file', 'Revise memo')
        self.assertEqual(commit_office_session(session.pk, self.owner, updated, 'Revise memo'), (2, True))
        self.assertEqual(commit_office_session(session.pk, self.owner, updated, 'Revise memo'), (2, False))
        document.refresh_from_db()
        self.assertEqual(document.current_version, 2)
        self.assertIsNone(document.checked_out_by_id)
        self.assertEqual(document.versions.count(), 2)
        with document.versions.get(number=1).file.open('rb') as stored:
            self.assertEqual(stored.read(), original)
