import hashlib
from io import BytesIO
import zipfile
from unittest.mock import patch
from lxml import etree
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase
from rest_framework.exceptions import ValidationError
from Platform_Core.models import AuditEventLog
from SL_Records import tests as fixtures
from SL_Records.models import OfficeEditingPolicy, OfficeEditSession
from SL_Records.office_policy import enable_word_tracking, prepare_working_copy, onlyoffice_review, WORD, REL, TYPES
from SL_Records.services import add_version
from SL_Records import test_connectors as connectors


def package(settings=None, *, external=False):
    result = BytesIO()
    with zipfile.ZipFile(result, 'w') as archive:
        archive.writestr('[Content_Types].xml', f'<Types xmlns="{TYPES}"/>')
        archive.writestr('word/document.xml', f'<w:document xmlns:w="{WORD}"><w:body><w:p><w:r><w:t>Unchanged words</w:t></w:r></w:p></w:body></w:document>')
        if settings is not None:
            archive.writestr('word/settings.xml', settings)
            mode = ' TargetMode="External"' if external else ''
            archive.writestr('word/_rels/document.xml.rels', f'<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"{mode}/></Relationships>')
        archive.writestr('word/media/preserved.bin', b'unchanged-media')
    return result.getvalue()


class WordPreparationTests(SimpleTestCase):
    def test_adds_linked_tracking_settings_preserves_content_and_is_idempotent(self):
        original = package()
        prepared = enable_word_tracking(original)
        with zipfile.ZipFile(BytesIO(original)) as before, zipfile.ZipFile(BytesIO(prepared)) as after:
            for name in ['word/document.xml', 'word/media/preserved.bin']:
                self.assertEqual(before.read(name), after.read(name))
            root = etree.fromstring(after.read('word/settings.xml'))
            self.assertEqual(root.find('{'+WORD+'}trackRevisions').get('{'+WORD+'}val'), 'true')
            self.assertIn(b'settings.xml', after.read('word/_rels/document.xml.rels'))
            self.assertIn(b'/word/settings.xml', after.read('[Content_Types].xml'))
        self.assertEqual(enable_word_tracking(prepared), prepared)

    def test_existing_settings_and_compatibility_namespaces_survive(self):
        original = package(f'<w:settings xmlns:w="{WORD}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" mc:Ignorable="w14"><w:zoom w:percent="90"/><w:trackRevisions w:val="false"/><w14:docId w14:val="123"/></w:settings>')
        with zipfile.ZipFile(BytesIO(enable_word_tracking(original))) as after:
            root = etree.fromstring(after.read('word/settings.xml'))
            self.assertIn('w14', root.nsmap)
            self.assertEqual(root.find('{'+WORD+'}zoom').get('{'+WORD+'}percent'), '90')
            self.assertEqual(root.find('{'+WORD+'}trackRevisions').get('{'+WORD+'}val'), 'true')

    def test_rejects_malformed_external_and_signed_packages(self):
        for body in [b'not-docx', package('<not-settings/>'), package(f'<w:settings xmlns:w="{WORD}"/>', external=True)]:
            with self.assertRaises(ValidationError):
                enable_word_tracking(body)
        stream = BytesIO(package())
        with zipfile.ZipFile(stream, 'a') as archive:
            archive.writestr('_xmlsignatures/sig1.xml', '<signature/>')
        with self.assertRaises(ValidationError):
            enable_word_tracking(stream.getvalue())


class OfficePolicyTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def test_admin_only_tenant_setting_is_validated_persisted_and_audited(self):
        url = '/api/records/office/settings/'
        self.assertTrue(self.client.get(url).data['auto_track_changes'])
        self.assertEqual(self.client.post(url, {'auto_track_changes': 'false'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(url, {'auto_track_changes': False}, format='json').status_code, 200)
        self.assertFalse(self.client.get(url).data['auto_track_changes'])
        audit = AuditEventLog.objects.get(event_type='records_office_editing_policy')
        self.assertEqual(audit.metadata['before'], {'auto_track_changes': True})
        self.assertEqual(onlyoffice_review(self.tenant, 'docx'), {})
        self.assertEqual(prepare_working_copy(self.tenant, '.docx', b'unchanged'), b'unchanged')
        # The other organization retains its default and cannot inherit this row.
        self.assertEqual(onlyoffice_review(self.foreign, 'docx')['review']['trackChanges'], True)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {'auto_track_changes': True}, format='json').status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(url).status_code, (401, 403))

    def test_policy_only_applies_to_new_word_sessions(self):
        self.assertTrue(onlyoffice_review(self.tenant, 'docx')['review']['trackChanges'])
        for suffix in ['xlsx', 'pptx', 'txt']:
            self.assertEqual(onlyoffice_review(self.tenant, suffix), {})
            self.assertEqual(prepare_working_copy(self.tenant, '.'+suffix, b'original'), b'original')


class MicrosoftTrackingTests(TestCase):
    document = fixtures.RecordsTests.document
    config = connectors.MicrosoftTests.config
    def setUp(self):
        connectors.MicrosoftTests.setUp(self)
        OfficeEditingPolicy.objects.filter(tenant=self.tenant).update(auto_track_changes=True)

    @patch('SL_Records.microsoft.graph')
    def test_prepared_word_copy_tracks_changes_without_modifying_original_or_empty_version(self, graph):
        self.config()
        document = self.document()
        original = package()
        version = add_version(document, SimpleUploadedFile('memo.docx', original), self.owner, reason='Capture')
        graph.return_value = {'id': 'tracking-copy', 'webUrl': 'https://example.sharepoint.com/memo.docx'}
        response = self.client.post(f'/api/records/documents/{document.pk}/office/', {'consent': True}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        prepared = graph.call_args.args[3]
        self.assertNotEqual(prepared, original)
        self.assertEqual(prepared, enable_word_tracking(prepared))
        with version.file.open('rb') as source:
            self.assertEqual(source.read(), original)
        session = OfficeEditSession.objects.get(pk=response.data['id'])
        self.assertEqual(session.working_copy_sha256, hashlib.sha256(prepared).hexdigest())
        graph.side_effect = [prepared, {}]
        saved = self.client.post(f'/api/records/office-sessions/{session.pk}/save/', {}, format='json')
        self.assertEqual(saved.status_code, 200, saved.data)
        document.refresh_from_db()
        self.assertEqual(document.current_version, 1)
        self.assertIsNone(document.checked_out_by_id)

    @patch('SL_Records.microsoft.graph')
    def test_invalid_word_fails_before_checkout_or_remote_upload(self, graph):
        self.config()
        document = self.document()
        add_version(document, SimpleUploadedFile('bad.docx', b'invalid'), self.owner, reason='Capture')
        response = self.client.post(f'/api/records/documents/{document.pk}/office/', {'consent': True}, format='json')
        self.assertEqual(response.status_code, 400)
        graph.assert_not_called()
        document.refresh_from_db()
        self.assertIsNone(document.checked_out_by_id)
