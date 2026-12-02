from pathlib import Path
from unittest.mock import patch
from django.test import TestCase
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from SL_Records import tests as fixtures
from SL_Projects.models import Project, ProjectDocument
from SL_Weighbridge.models import OverweightEvent


class MediaAccessTests(TestCase):
    setUp = fixtures.RecordsTests.setUp

    def test_anonymous_storage_paths_do_not_expose_business_files(self):
        self.client.force_authenticate(None)
        for prefix in ('projects/documents', 'transaction_images', 'manual_receipts', 'vehicle_images', 'overweight_images', 'generated_reports', 'config_files', 'unknown'):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.client.get(f'/media/{prefix}/known-file.pdf').status_code, 403)
        self.assertEqual(self.client.get('/media/records_private/known-file.docx').status_code, 404)

    def test_branding_remains_public_and_cannot_traverse_storage(self):
        from django.conf import settings
        root = Path(settings.MEDIA_ROOT)
        (root / 'tenant_logos').mkdir(parents=True)
        (root / 'tenant_logos' / 'test.png').write_bytes(b'branding-image')
        (root / 'secret.png').write_bytes(b'private-file')
        self.client.force_authenticate(None)
        response = self.client.get('/media/tenant_logos/test.png')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'branding-image')
        self.assertEqual(self.client.get('/media/tenant_logos/../secret.png').status_code, 404)
        self.assertEqual(self.client.get('/media/tenant_logos/file.html').status_code, 403)

    def test_legacy_project_file_requires_existing_project_access(self):
        project = Project.objects.create(tenant=self.tenant, branch=self.branch, code='AUTH', name='Private project', owner=self.owner, created_by=self.owner)
        record = ProjectDocument.objects.create(project=project, uploaded_by=self.owner, original_name='secret.txt', file=SimpleUploadedFile('secret.txt', b'private project content'))
        response = self.client.get(record.file.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'private project content')
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.client.force_authenticate(self.foreign_user)
        self.assertIn(self.client.get(record.file.url).status_code, (403, 404))

    @patch('Platform_Core.platform.get_active_tenant_module_slugs', return_value={'weighbridge'})
    def test_surveillance_image_checks_permission_and_tenant(self, _modules):
        event = OverweightEvent.objects.create(tenant=self.tenant, net_weight=100, threshold_at_capture=90,
            camera_image=SimpleUploadedFile('camera.jpg', b'private-camera-image'))
        self.assertEqual(self.client.get(event.camera_image.url).status_code, 404)
        permission = Permission.objects.get(content_type__app_label='SL_Weighbridge', codename='view_overweightevent')
        self.editor_role.permissions.add(permission)
        response = self.client.get(event.camera_image.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'private-camera-image')
        # Cameras can share storage names across surveillance models. The
        # authorized event's permission still controls its referenced image.
        from django.conf import settings
        shared = Path(settings.MEDIA_ROOT) / 'vehicle_images/shared.jpg'
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_bytes(b'shared-camera-image')
        event.camera_image.name = 'vehicle_images/shared.jpg'
        event.save(update_fields=['camera_image'])
        shared_response = self.client.get(event.camera_image.url)
        self.assertEqual(shared_response.status_code, 200)
        self.assertEqual(b''.join(shared_response.streaming_content), b'shared-camera-image')
        self.foreign_user.user_permissions.add(permission)
        self.client.force_authenticate(self.foreign_user)
        self.assertEqual(self.client.get(event.camera_image.url).status_code, 404)
