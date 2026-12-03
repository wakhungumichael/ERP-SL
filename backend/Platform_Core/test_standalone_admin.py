from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.admin import AdminSite
from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, override_settings

from Platform_Core.admin import TenantAdmin
from Platform_Core.models import Tenant


class StandaloneOrganizationAdminTests(SimpleTestCase):
    def setUp(self):
        self.admin = TenantAdmin(Tenant, AdminSite())
        self.request = SimpleNamespace(user=SimpleNamespace(has_perm=lambda permission: True))

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_standalone_superuser_cannot_add_organization(self):
        self.assertFalse(self.admin.has_add_permission(self.request))
        with self.assertRaises(PermissionDenied):
            self.admin.save_model(self.request, Tenant(name='Extra', code='extra'), None, False)

    @override_settings(SL_PRODUCT_PROFILE='erp')
    def test_saas_admin_retains_add_permission(self):
        self.assertTrue(self.admin.has_add_permission(self.request))

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_standalone_existing_organization_remains_editable(self):
        with patch('Platform_Core.admin.AuditAdminMixin.save_model') as save:
            self.admin.save_model(self.request, Tenant(name='KSB', code='ksb'), None, True)
        save.assert_called_once()
