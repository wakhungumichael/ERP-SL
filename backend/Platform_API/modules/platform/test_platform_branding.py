# Copyright (c) 2026 Siakora Labs Limited. Author: Michael Wakhungu.
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from Platform_Core.models import PlatformBrandingSettings, Tenant, TenantSettings, TenantUserProfile


class PlatformBrandingIsolationTests(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser("branding-admin", "admin@example.test", "pass")
        self.superadmin_client = APIClient()
        self.superadmin_client.force_authenticate(self.superadmin)
        self.tenant_a = Tenant.objects.create(name="Tenant A", code="tenant-a", is_active=True)
        self.tenant_b = Tenant.objects.create(name="Tenant B", code="tenant-b", is_active=True)
        TenantSettings.objects.create(tenant=self.tenant_a, workspace_name="Tenant A Workspace", primary_color="#AA1111")
        TenantSettings.objects.create(tenant=self.tenant_b, workspace_name="Tenant B Workspace", primary_color="#2222BB")
        self.platform_url = reverse("platform-branding-settings")
        self.public_url = reverse("platform-public-site")

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_standalone_branding_keeps_identity_but_disables_marketing_and_registration(self):
        original = TenantSettings.objects.get(tenant=self.tenant_a)
        original.login_page_config = {'show_public_registration': True, 'show_landing_page_link': True, 'show_pricing_card': True,
                                      'description': 'Old ERP sales paragraph'}
        original.landing_page_config = {'enabled': True}
        original.save()
        response = APIClient().get(self.public_url, {'tenant_code': self.tenant_a.code})
        data = response.data['data']
        self.assertEqual(data['branding']['primary_color'], '#AA1111')
        self.assertEqual(data['tenant']['code'], self.tenant_a.code)
        self.assertFalse(data['landing_page']['enabled'])
        for key in ['show_public_registration', 'show_landing_page_link', 'show_pricing_card']:
            self.assertFalse(data['login_page'][key])
        self.assertEqual(data['login_page']['description'], '')
        self.assertEqual(data['plans'], [])
        self.assertEqual(data['modules'], [])
        self.assertEqual(data['footer_menu'], [])
        original.refresh_from_db()
        self.assertTrue(original.login_page_config['show_public_registration'])
        registration = APIClient().post(reverse('platform-auth-register'), {'name': 'Attempt', 'email': 'new@example.test', 'password': 'pass'}, format='json')
        self.assertEqual(registration.status_code, 403)
        self.assertFalse(User.objects.filter(email='new@example.test').exists())

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_superadmin_role_creation_and_rename_keep_selected_organization_scope(self):
        from django.contrib.auth.models import Group
        from Platform_Core.models import OrganizationMembership
        response = self.superadmin_client.post(reverse('platform-role-list') + f'?tenant_id={self.tenant_a.pk}', {'name': 'Registry Clerk'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        role = Group.objects.get(pk=response.data['id'])
        self.assertEqual(role.name, f'tenant:{self.tenant_a.pk}:Registry Clerk')
        membership = OrganizationMembership.objects.create(user=self.superadmin, tenant=self.tenant_a, role_group_name=role.name, active_role_group_name=role.name)
        response = self.superadmin_client.patch(reverse('platform-role-detail', kwargs={'pk': role.pk}), {'name': 'Registry Supervisor'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        role.refresh_from_db(); membership.refresh_from_db()
        self.assertEqual(role.name, f'tenant:{self.tenant_a.pk}:Registry Supervisor')
        self.assertEqual(membership.active_role_group_name, role.name)
        self.assertEqual(membership.role_group_name, role.name)

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_standalone_rejects_organization_creation_even_by_superadmin(self):
        for client in [self.superadmin_client, APIClient()]:
            if client is not self.superadmin_client:
                member = User.objects.create_user('standalone-org-creator')
                client.force_authenticate(member)
            response = client.post(reverse('tenant-list'), {'name': 'Forbidden organization', 'code': 'extra-org'}, format='json')
            self.assertEqual(response.status_code, 403, response.data)
            provision = client.post(reverse('tenant-provision'), {'name': 'Forbidden organization', 'code': 'extra-org'}, format='json')
            self.assertEqual(provision.status_code, 403, provision.data)
        self.assertFalse(Tenant.objects.filter(code='extra-org').exists())

    @override_settings(SL_PRODUCT_PROFILE='edrms')
    def test_single_signin_accepts_superadmin_and_member_but_requires_password_and_membership(self):
        from Platform_Core.models import OrganizationMembership
        member = User.objects.create_user('standalone-member', password='Member test password 2026!')
        OrganizationMembership.objects.create(user=member, tenant=self.tenant_a, is_active=True, is_default=True)
        endpoint = reverse('platform-auth-token')
        admin = APIClient().post(endpoint, {'username': self.superadmin.username, 'password': 'pass'}, format='json')
        self.assertEqual(admin.status_code, 200, admin.data)
        self.assertTrue(admin.data['data']['user']['is_superuser'])
        regular = APIClient().post(endpoint, {'username': member.username, 'password': 'Member test password 2026!'}, format='json')
        self.assertEqual(regular.status_code, 200, regular.data)
        self.assertFalse(regular.data['data']['user']['is_superuser'])
        self.assertEqual(regular.data['data']['user']['organization_id'], self.tenant_a.pk)
        denied = APIClient().post(endpoint, {'username': member.username, 'password': 'Member test password 2026!', 'tenant_code': self.tenant_b.code}, format='json')
        self.assertEqual(denied.status_code, 400)
        wrong = APIClient().post(endpoint, {'username': self.superadmin.username, 'password': 'wrong'}, format='json')
        self.assertEqual(wrong.status_code, 400)

    def test_saas_public_site_uses_platform_profile_not_a_tenant(self):
        response = self.superadmin_client.put(
            self.platform_url,
            {"branding_mode": "saas", "platform_name": "SL ERP Cloud", "primary_color": "#009966"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        public = APIClient().get(self.public_url)
        self.assertEqual(public.status_code, 200, public.data)
        self.assertEqual(public.data["data"]["site_scope"], "platform")
        self.assertEqual(public.data["data"]["branding"]["primary_color"], "#009966")

        tenant_public = APIClient().get(self.public_url, {"tenant_code": self.tenant_a.code})
        self.assertEqual(tenant_public.status_code, 200, tenant_public.data)
        self.assertEqual(tenant_public.data["data"]["site_scope"], "tenant")
        self.assertEqual(tenant_public.data["data"]["branding"]["primary_color"], "#AA1111")

    def test_dedicated_mode_uses_the_selected_tenant_brand(self):
        response = self.superadmin_client.put(
            self.platform_url,
            {"branding_mode": "dedicated", "dedicated_tenant": self.tenant_b.id},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

        public = APIClient().get(self.public_url)
        self.assertEqual(public.status_code, 200, public.data)
        self.assertEqual(public.data["data"]["site_scope"], "dedicated")
        self.assertEqual(public.data["data"]["branding"]["primary_color"], "#2222BB")

    def test_tenant_user_cannot_change_platform_branding(self):
        tenant_user = User.objects.create_user("tenant-branding-user", "tenant@example.test", "pass")
        client = APIClient()
        client.force_authenticate(tenant_user)
        response = client.put(self.platform_url, {"platform_name": "Attempted takeover"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(PlatformBrandingSettings.objects.filter(platform_name="Attempted takeover").exists())


class TenantThemeTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Theme tenant", code="theme-tenant")
        self.admin = User.objects.create_user("theme-admin")
        TenantUserProfile.objects.create(user=self.admin, tenant=self.tenant, is_tenant_admin=True)
        self.member = User.objects.create_user("theme-member")
        TenantUserProfile.objects.create(user=self.member, tenant=self.tenant)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.url = reverse("tenant-settings", args=[self.tenant.pk])

    def test_palette_persists_and_is_available_to_workspace_members(self):
        palette = {"primary_color": "#000000", "secondary_color": "#ffffff", "accent_color": "#00ff00", "sidebar_color": "#123456"}
        response = self.client.put(self.url, palette, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.client.force_authenticate(self.member)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        for field, value in palette.items():
            self.assertEqual(response.data["data"][field], value)
            self.assertEqual(getattr(TenantSettings.objects.get(tenant=self.tenant), field), value)
        self.assertNotIn("smtp_password", response.data["data"])
        denied = self.client.put(self.url, {"primary_color": "#ffffff"}, format="json")
        self.assertEqual(denied.status_code, 403)

    def test_dashboard_visibility_is_saved_by_admin_and_readable_by_members(self):
        self.assertTrue(TenantSettings.objects.get_or_create(tenant=self.tenant)[0].show_dashboard)
        response = self.client.put(self.url, {'show_dashboard': False}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(TenantSettings.objects.get(tenant=self.tenant).show_dashboard)
        self.client.force_authenticate(self.member)
        self.assertIs(self.client.get(self.url).data['data']['show_dashboard'], False)
        self.assertEqual(self.client.put(self.url, {'show_dashboard': True}, format='json').status_code, 403)

    def test_invalid_colors_are_rejected(self):
        for field in ("primary_color", "secondary_color", "accent_color", "sidebar_color"):
            with self.subTest(field=field):
                response = self.client.put(self.url, {field: "not-a-color"}, format="json")
                self.assertEqual(response.status_code, 400, response.data)

    def test_optional_colors_can_be_reset(self):
        response = self.client.put(self.url, {"secondary_color": "#fff"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.put(self.url, {"secondary_color": "", "accent_color": "", "sidebar_color": ""}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(TenantSettings.objects.get(tenant=self.tenant).secondary_color, "")
