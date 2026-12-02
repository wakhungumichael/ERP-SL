import json
import tempfile
from datetime import timedelta
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from Platform_API.modules.mixins import has_active_permission
from Platform_Core.models import (Tenant, TenantBranch, OrganizationMembership, ModuleDefinition,
    TenantModuleActivation, TenantSubscription, SubscriptionPlan)
from SL_Records.models import Document, DocumentAccess, RetentionSchedule
from SL_Records.roles import ROLE_SPECS
from SL_Records.services import add_version, event


class RecordsRoleSetupTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        settings = override_settings(RECORDS_STORAGE_ROOT=Path(self.directory.name) / 'private')
        settings.enable()
        self.addCleanup(settings.disable)
        self.credentials = Path(self.directory.name) / 'credentials.json'
        self.tenant = Tenant.objects.create(code='role-fixture', name='Role fixture')
        self.branch = TenantBranch.objects.create(tenant=self.tenant, name='Main')
        self.owner = get_user_model().objects.create_user('role-owner')
        OrganizationMembership.objects.create(tenant=self.tenant, user=self.owner, is_default=True, is_org_admin=True)
        for slug in ['records', 'platform-core']:
            module, _ = ModuleDefinition.objects.get_or_create(slug=slug, defaults={'name':slug})
            TenantModuleActivation.objects.create(tenant=self.tenant, module=module)
        self.plan = SubscriptionPlan.objects.create(code='roles-fixture-plan', name='Role fixture plan', max_users=20)
        TenantSubscription.objects.create(tenant=self.tenant, plan=self.plan, status='active')

    def seed(self):
        call_command('seed_records_roles', tenant=self.tenant.code, owner=self.owner.username,
            with_demo_users=True, username_prefix='fixture', branch_id=self.branch.pk,
            credentials_file=self.credentials, stdout=StringIO())

    def user(self, code):
        return get_user_model().objects.get(username=f'fixture_{code}')

    def client_for(self, code):
        client = APIClient()
        client.force_authenticate(self.user(code))
        return client

    def test_scope_permissions_and_real_password_authentication(self):
        self.seed()
        data = json.loads(self.credentials.read_text())['users']
        self.assertEqual(len({row['initial_password'] for row in data}), len(ROLE_SPECS))
        for code, (_, expected) in ROLE_SPECS.items():
            user = self.user(code)
            member = OrganizationMembership.objects.get(user=user, tenant=self.tenant)
            self.assertFalse(user.is_staff or user.is_superuser or member.is_org_admin)
            self.assertEqual(member.branch_id, self.branch.pk)
            self.assertEqual(user.groups.count(), 1)
            actual = set(user.get_all_permissions())
            self.assertEqual(actual, expected)
            self.assertTrue(has_active_permission(user, 'SL_Records.view_document'))
            self.assertFalse(has_active_permission(user, 'SL_Records.delete_document'))
        row = next(row for row in data if row['username'] == 'fixture_reader')
        client = APIClient()
        response = client.post('/api/platform/auth/token/', {'username':row['username'],
            'password':row['initial_password'], 'tenant_code':self.tenant.code}, format='json')
        self.assertEqual(response.status_code, 200)
        foreign = Tenant.objects.create(code='role-foreign', name='Foreign')
        response = client.post('/api/platform/auth/token/', {'username':row['username'],
            'password':row['initial_password'], 'tenant_code':foreign.code}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(OrganizationMembership.objects.filter(user=self.user('reader'), tenant=foreign).exists())

    def test_author_registry_reader_and_configuration_separation(self):
        self.seed()
        payload = {'title':'Role capture'}
        self.assertEqual(self.client_for('reader').post('/api/records/documents/', payload).status_code, 403)
        self.assertEqual(self.client_for('approver').post('/api/records/documents/', payload).status_code, 403)
        author = self.client_for('author')
        response = author.post('/api/records/documents/', payload, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        document = Document.objects.get(pk=response.data['id'])
        add_version(document, SimpleUploadedFile('role.txt', b'Role test bytes'), self.user('author'), reason='Fixture upload')
        DocumentAccess.objects.create(document=document, user=self.user('registry'), can_edit=True)
        path = f'/api/records/documents/{document.pk}/actions/register/'
        self.assertEqual(author.post(path, {'reason':'Register'}).status_code, 403)
        self.assertEqual(self.client_for('registry').post(path, {'reason':'Register'}).status_code, 200)
        self.assertEqual(self.client_for('reader').get('/api/records/capture-health/').status_code, 403)
        self.assertEqual(self.client_for('config').get('/api/records/capture-health/').status_code, 200)
        self.assertEqual(self.client_for('config').post('/api/records/documents/', payload).status_code, 403)

    def test_legal_hold_and_distinct_disposition_roles(self):
        self.seed()
        schedule = RetentionSchedule.objects.create(tenant=self.tenant, name='Fixture disposal', retention_days=1, final_action='dispose')
        document = Document.objects.create(tenant=self.tenant, owner=self.owner, created_by=self.owner, branch=self.branch,
            reference='ROLE-RECORD', title='Fixture record', record_status='archived',
            retention_schedule=schedule, retention_due=timezone.localdate()-timedelta(days=1))
        event(document, self.owner, 'declare', 'Fixture declaration')
        DocumentAccess.objects.create(document=document, user=self.user('records'), can_edit=True)
        records, legal, approver = self.client_for('records'), self.client_for('legal'), self.client_for('disposition')
        base = f'/api/records/documents/{document.pk}/actions/'
        self.assertEqual(records.post(base+'hold/', {'reason':'Hold'}).status_code, 403)
        response = legal.post(base+'hold/', {'reason':'Fixture legal hold'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(records.post(base+'request-disposition/', {'reason':'Review expired record'}).status_code, 400)
        hold = document.legal_holds.get(released_at__isnull=True)
        self.assertEqual(legal.post(base+'release-hold/', {'hold_id':hold.pk, 'reason':'Fixture resolved'}).status_code, 200)
        self.assertEqual(records.post(base+'request-disposition/', {'reason':'Review expired record'}).status_code, 200)
        self.assertEqual(records.post(base+'approve-disposition/', {'reason':'Same officer'}).status_code, 400)
        self.assertEqual(approver.post(base+'approve-disposition/', {'reason':'Independent officer'}).status_code, 200)
        document.refresh_from_db()
        self.assertEqual(document.record_status, 'disposed')

    def test_repeat_preserves_customizations_and_rejects_quota_or_account_collisions(self):
        self.plan.max_users = 1
        self.plan.save()
        with self.assertRaises(CommandError):
            self.seed()
        self.assertFalse(Group.objects.filter(name__startswith=f'tenant:{self.tenant.pk}:EDRMS').exists())
        self.plan.max_users = 20
        self.plan.save()
        collision = get_user_model().objects.create_user('fixture_author')
        with self.assertRaises(CommandError):
            self.seed()
        self.assertFalse(OrganizationMembership.objects.filter(user=collision, tenant=self.tenant).exists())
        collision.delete()
        self.seed()
        original_file = self.credentials.read_bytes()
        user = self.user('author')
        original_hash = user.password
        user.groups.get().permissions.clear()
        self.seed()
        user.refresh_from_db()
        self.assertEqual(user.password, original_hash)
        self.assertEqual(user.groups.get().permissions.count(), 0)
        self.assertEqual(self.credentials.read_bytes(), original_file)
