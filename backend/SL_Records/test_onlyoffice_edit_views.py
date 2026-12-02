from io import BytesIO
from unittest.mock import patch
import zipfile
import jwt
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from SL_Records import tests as fixtures
from SL_Records.models import CollaborativeOfficeSession, LegalHold
from SL_Records.services import add_version
from urllib.parse import urlsplit
from time import time


@override_settings(RECORDS_ONLYOFFICE_EDITING_ENABLED=True, RECORDS_ONLYOFFICE_URL='https://office.example.test',
    RECORDS_ONLYOFFICE_ERP_ORIGIN='https://erp.example.test', RECORDS_PUBLIC_URL='https://erp.example.test',
    RECORDS_ONLYOFFICE_JWT_SECRET='test-secret-' * 4)
class OnlyOfficeEditViewsTests(TestCase):
    setUp = fixtures.RecordsTests.setUp
    document = fixtures.RecordsTests.document

    def file(self, text):
        result = BytesIO()
        with zipfile.ZipFile(result, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('word/document.xml', text)
        return result.getvalue()

    def session(self):
        document = self.document()
        add_version(document, SimpleUploadedFile('memo.docx', self.file('original')), self.owner, reason='Capture')
        response = self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return document, CollaborativeOfficeSession.objects.get(document=document), response.data['config']

    def signed(self, payload, operation):
        return 'Bearer ' + jwt.encode({'payload': payload, 'operation': operation}, 'test-secret-' * 4, algorithm='HS256')

    def test_admin_policy_starts_word_tracking_in_signed_edit_config_only(self):
        from SL_Records.models import OfficeEditingPolicy
        document, _, config = self.session()
        self.assertTrue(config['editorConfig']['customization']['review']['trackChanges'])
        claims = jwt.decode(config['token'], 'test-secret-' * 4, algorithms=['HS256'])
        self.assertTrue(claims['editorConfig']['customization']['review']['trackChanges'])
        OfficeEditingPolicy.objects.create(tenant=self.tenant, auto_track_changes=False)
        config = self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json').data['config']
        self.assertNotIn('review', config['editorConfig']['customization'])

    def test_session_and_source_require_signed_server_request(self):
        document, session, config = self.session()
        source = f'/api/records/onlyoffice-sessions/{session.key}/source/'
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(source).status_code, 400)
        header = self.signed({'url': config['document']['url']}, 'download')
        self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=header).status_code, 200)
        LegalHold.objects.create(document=document, reason='Preserve', placed_by=self.owner)
        self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=header).status_code, 400)

    @patch('Platform_API.modules.records.onlyoffice_edit_views.fetch_saved_file')
    def test_signed_callback_commits_only_for_participant_and_is_idempotent(self, fetch):
        document, session, _ = self.session()
        callback = f'/api/records/onlyoffice-sessions/{session.key}/callback/'
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(callback, {}, format='json').data, {'error': 1})
        payload = {'key': str(session.key), 'status': 2, 'users': [str(self.owner.pk)], 'url': 'https://office.example.test/cache/file'}
        fetch.return_value = self.file('updated')
        header = self.signed(payload, 'callback')
        self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=header).data, {'error': 0})
        self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=header).data, {'error': 0})
        document.refresh_from_db()
        self.assertEqual(document.current_version, 2)
        self.assertIsNone(document.checked_out_by_id)
        self.assertEqual(document.versions.count(), 2)
        payload['users'] = [str(self.reader.pk)]
        self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=self.signed(payload, 'callback')).data, {'error': 1})

    def test_disabled_does_not_allocate_checkout(self):
        document = self.document()
        add_version(document, SimpleUploadedFile('memo.docx', self.file('original')), self.owner, reason='Capture')
        with self.settings(RECORDS_ONLYOFFICE_EDITING_ENABLED=False):
            self.assertEqual(self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json').status_code, 400)
        document.refresh_from_db()
        self.assertIsNone(document.checked_out_by_id)

    def test_spreadsheets_and_presentations_use_their_native_apps_and_full_toolbar(self):
        for suffix, kind, part in [('csv', 'cell', None), ('xlsx', 'cell', 'xl/workbook.xml'), ('pptx', 'slide', 'ppt/presentation.xml')]:
            with self.subTest(format=suffix):
                document = self.document()
                body = b'Name,Value\nFirst,10\n'
                if part:
                    stream = BytesIO()
                    with zipfile.ZipFile(stream, 'w') as archive:
                        archive.writestr('[Content_Types].xml', '<Types/>')
                        archive.writestr(part, '<root/>')
                    body = stream.getvalue()
                add_version(document, SimpleUploadedFile('sample.' + suffix, body), self.owner, reason='Capture')
                preview = self.client.get(f'/api/records/documents/{document.pk}/versions/1/office-preview/')
                self.assertEqual(preview.status_code, 200, preview.data)
                self.assertEqual(preview.data['config']['documentType'], kind)
                self.assertFalse(preview.data['config']['document']['permissions']['edit'])
                response = self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                config = response.data['config']
                self.assertEqual(config['documentType'], kind)
                self.assertEqual(config['document']['fileType'], suffix)
                self.assertEqual(config['type'], 'desktop')
                self.assertFalse(config['editorConfig']['customization']['compactToolbar'])
                self.assertNotIn('review', config['editorConfig']['customization'])

    @patch('Platform_API.modules.records.onlyoffice_edit_views.fetch_saved_file')
    def test_csv_callback_keeps_values_and_original_or_correctly_labels_native_xlsx(self, fetch):
        for output_format in ['csv', 'xlsx']:
            with self.subTest(format=output_format):
                document = self.document()
                original = f'Name,Value\n{output_format},10\n'.encode()
                add_version(document, SimpleUploadedFile('values.csv', original), self.owner, reason='Capture')
                self.client.force_authenticate(self.owner)
                response = self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json')
                self.assertEqual(response.status_code, 200, response.data)
                session = CollaborativeOfficeSession.objects.get(document=document)
                body = f'Name,Value\n{output_format},20\n'.encode()
                if output_format == 'xlsx':
                    stream = BytesIO()
                    with zipfile.ZipFile(stream, 'w') as archive:
                        archive.writestr('[Content_Types].xml', '<Types/>')
                        archive.writestr('xl/workbook.xml', '<workbook/>')
                    body = stream.getvalue()
                fetch.return_value = body
                payload = {'key': str(session.key), 'status': 2, 'users': [str(self.owner.pk)],
                    'url': 'https://office.example.test/cache/file', 'filetype': output_format}
                self.client.force_authenticate(None)
                callback = f'/api/records/onlyoffice-sessions/{session.key}/callback/'
                self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=self.signed(payload, 'callback')).data, {'error': 0})
                self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=self.signed(payload, 'callback')).data, {'error': 0})
                document.refresh_from_db()
                self.assertEqual(document.current_version, 2)
                self.assertIsNone(document.checked_out_by_id)
                saved = document.versions.get(number=2)
                self.assertEqual(saved.original_name, 'values.' + output_format)
                with document.versions.get(number=1).file.open('rb') as source:
                    self.assertEqual(source.read(), original)
                with saved.file.open('rb') as source:
                    self.assertEqual(source.read(), body)

    @patch('Platform_API.modules.records.onlyoffice_edit_views.fetch_saved_file')
    def test_csv_rejects_binary_mislabelled_as_text_and_foreign_output_formats(self, fetch):
        document = self.document()
        add_version(document, SimpleUploadedFile('values.csv', b'a,b\n1,2'), self.owner, reason='Capture')
        self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json')
        session = CollaborativeOfficeSession.objects.get(document=document)
        self.client.force_authenticate(None)
        for filetype, body in [('csv', b'PK\x03\x04wrong format'), ('csv', b'\x00binary'), ('docx', self.file('wrong kind'))]:
            fetch.return_value = body
            payload = {'key': str(session.key), 'status': 2, 'users': [str(self.owner.pk)], 'filetype': filetype,
                'url': 'https://office.example.test/cache/file'}
            callback = f'/api/records/onlyoffice-sessions/{session.key}/callback/'
            self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=self.signed(payload, 'callback')).data, {'error': 1})
        document.refresh_from_db()
        self.assertEqual(document.current_version, 1)
        self.assertEqual(document.checked_out_by_id, self.owner.pk)

    def preview_config(self):
        document = self.document()
        add_version(document, SimpleUploadedFile('memo.docx', self.file('original')), self.owner, reason='Capture')
        self.client.force_authenticate(self.reader)
        response = self.client.get(f'/api/records/documents/{document.pk}/versions/1/office-preview/')
        self.assertEqual(response.status_code, 200, response.data)
        return document, response.data['config']

    def test_reader_can_view_without_edit_rights_checkout_or_save_callback(self):
        document, config = self.preview_config()
        self.assertEqual(config['editorConfig']['mode'], 'view')
        self.assertFalse(config['document']['permissions']['edit'])
        self.assertNotIn('callbackUrl', config['editorConfig'])
        signed = jwt.decode(config['token'], 'test-secret-' * 4, algorithms=['HS256'])
        self.assertEqual(signed['document'], config['document'])
        self.assertEqual(signed['editorConfig']['mode'], 'view')
        document.refresh_from_db()
        self.assertIsNone(document.checked_out_by_id)
        self.assertEqual(document.versions.count(), 1)
        self.assertFalse(CollaborativeOfficeSession.objects.filter(document=document).exists())
        self.assertEqual(self.client.post(f'/api/records/documents/{document.pk}/onlyoffice/', {}, format='json').status_code, 403)

    @patch('Platform_Core.platform.get_active_tenant_module_slugs', return_value={'records'})
    def test_preview_source_requires_both_signed_server_request_and_current_read_access(self, _modules):
        document, config = self.preview_config()
        source = urlsplit(config['document']['url']).path
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(source).status_code, 400)
        header = self.signed({'url': config['document']['url']}, 'download')
        self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=header).status_code, 200)
        wrong = self.signed({'url': config['document']['url'] + 'other'}, 'download')
        self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=wrong).status_code, 400)
        with patch('django.core.signing.time.time', return_value=time() + 1900):
            self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=header).status_code, 400)
        self.reader_role.permissions.clear()
        self.assertEqual(self.client.get(source, HTTP_AUTHORIZATION=header).status_code, 403)

    def test_preview_does_not_bypass_tenant_access_or_disposition_but_allows_legal_holds(self):
        document, config = self.preview_config()
        url = f'/api/records/documents/{document.pk}/versions/1/office-preview/'
        self.client.force_authenticate(self.foreign_user)
        self.assertIn(self.client.get(url).status_code, (403, 404))
        self.client.force_authenticate(self.reader)
        LegalHold.objects.create(document=document, reason='Preserve', placed_by=self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)
        document.record_status = 'disposed'
        document.save(update_fields=['record_status'])
        self.assertEqual(self.client.get(url).status_code, 400)

    @patch('Platform_API.modules.records.onlyoffice_edit_views.fetch_saved_file')
    def test_hold_added_during_session_prevents_callback_commit(self, fetch):
        document, session, _ = self.session()
        LegalHold.objects.create(document=document, reason='Preserve', placed_by=self.owner)
        fetch.return_value = self.file('updated')
        payload = {'key': str(session.key), 'status': 2, 'users': [str(self.owner.pk)], 'url': 'https://office.example.test/cache/file'}
        self.client.force_authenticate(None)
        callback = f'/api/records/onlyoffice-sessions/{session.key}/callback/'
        self.assertEqual(self.client.post(callback, {}, format='json', HTTP_AUTHORIZATION=self.signed(payload, 'callback')).data, {'error': 1})
        document.refresh_from_db()
        self.assertEqual(document.current_version, 1)
        self.assertEqual(document.checked_out_by_id, self.owner.pk)
