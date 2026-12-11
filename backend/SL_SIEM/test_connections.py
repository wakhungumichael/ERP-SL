import json
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from Platform_Core.credentials import decrypt_credential
from Platform_Core.models import ModuleDefinition, OrganizationMembership, Tenant, TenantModuleActivation
from SL_SIEM.models import WazuhConnection
from SL_SIEM.providers import WazuhProvider


@override_settings(SECRET_KEY="isolated-siem-credential-test-key-for-acceptance", SL_PRODUCT_LICENSE_REQUIRED=False,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class WazuhConfigurationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(code="connection-alpha", name="Connection Alpha", status="active")
        cls.other = Tenant.objects.create(code="connection-beta", name="Connection Beta", status="active")
        module, _ = ModuleDefinition.objects.get_or_create(slug="siem", defaults={"name": "SL SIEM"})
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status="enabled")
        cls.admin = get_user_model().objects.create_user(username="connection.admin")
        cls.membership = OrganizationMembership.objects.create(user=cls.admin, tenant=cls.tenant,
            is_active=True, is_default=True, is_org_admin=True, role="owner")

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.payload = {"manager_url": "https://manager.example.test:55000", "indexer_url": "https://indexer.example.test:9200",
            "manager_user": "inventory-reader", "indexer_user": "alert-reader", "manager_password": "manager-test-password",
            "indexer_password": "indexer-test-password", "index_pattern": "wazuh-alerts-4.x-*", "dedicated": True, "enabled": False,
            "ca_certificate": ""}

    def save(self, **changes):
        return self.client.put("/api/siem/connection/", {**self.payload, **changes}, format="json")

    def test_save_encrypts_secrets_and_never_connects_or_returns_passwords(self):
        with patch("requests.Session.request") as network:
            response = self.save()
            self.assertEqual(response.status_code, 200, response.data)
            reopened = self.client.get("/api/siem/connection/")
            network.assert_not_called()
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        self.assertNotIn("manager-test-password", connection.manager_password_encrypted)
        self.assertEqual(decrypt_credential(connection.manager_password_encrypted, context=f"wazuh:{self.tenant.pk}:manager"), "manager-test-password")
        serialized = json.dumps(reopened.data, default=str)
        self.assertNotIn("manager-test-password", serialized)
        self.assertNotIn("indexer-test-password", serialized)
        self.assertNotIn(connection.manager_password_encrypted, serialized)
        self.assertTrue(reopened.data["manager_password_configured"])
        self.assertEqual(reopened["Cache-Control"], "private, no-store")

    def test_blank_passwords_keep_saved_credentials_and_new_address_requires_reentry(self):
        self.assertEqual(self.save().status_code, 200)
        original = WazuhConnection.objects.get(tenant=self.tenant).manager_password_encrypted
        response = self.save(manager_password="", indexer_password="")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(WazuhConnection.objects.get(tenant=self.tenant).manager_password_encrypted, original)
        with patch("requests.Session.request") as network:
            changed = self.save(manager_url="https://another.example.test:55000", manager_password="")
            self.assertEqual(changed.status_code, 400)
            network.assert_not_called()

    def test_configuration_and_ciphertext_are_bound_to_the_active_tenant(self):
        self.assertEqual(self.save().status_code, 200)
        connection = WazuhConnection.objects.get(tenant=self.tenant)
        with self.assertRaises(ImproperlyConfigured):
            decrypt_credential(connection.manager_password_encrypted, context=f"wazuh:{self.other.pk}:manager")
        with self.assertRaises(ImproperlyConfigured):
            WazuhProvider(self.other, connection=connection)
        OrganizationMembership.objects.filter(pk=self.membership.pk).update(is_default=False)
        OrganizationMembership.objects.create(user=self.admin, tenant=self.other, is_default=True, is_org_admin=True)
        response = self.client.get("/api/siem/connection/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["configured"])
        self.assertEqual(self.client.get("/api/siem/connection/?tenant_id=" + str(self.tenant.pk)).status_code, 403)

    def test_unprivileged_members_cannot_read_save_or_test_credentials(self):
        reader = get_user_model().objects.create_user(username="connection.reader")
        OrganizationMembership.objects.create(user=reader, tenant=self.tenant, is_default=True)
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get("/api/siem/connection/").status_code, 403)
        self.assertEqual(self.save().status_code, 403)
        self.assertEqual(self.client.post("/api/siem/connection/test/", {}, format="json").status_code, 403)

    def test_delegated_configuration_role_can_open_settings_without_event_access(self):
        user = get_user_model().objects.create_user(username="connection.configurator")
        group = Group.objects.create(name=f"tenant:{self.tenant.pk}:Wazuh configurator")
        group.permissions.add(Permission.objects.get(content_type__app_label="SL_SIEM", codename="configure_wazuh"))
        user.groups.add(group)
        OrganizationMembership.objects.create(user=user, tenant=self.tenant, is_default=True,
            role_group_name=group.name, active_role_group_name=group.name)
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get("/api/siem/status/").status_code, 200)
        self.assertEqual(self.client.get("/api/siem/connection/").status_code, 200)
        self.assertEqual(self.client.get("/api/siem/events/").status_code, 403)

    def test_https_certificates_scope_and_explicit_test_authorization(self):
        self.assertEqual(self.save(manager_url="http://manager.example.test").status_code, 400)
        self.assertEqual(self.save(manager_url="https://user:private-password@manager.example.test").status_code, 400)
        self.assertEqual(self.save(ca_certificate="-----BEGIN PRIVATE KEY----- not a CA").status_code, 400)
        self.assertEqual(self.save(enabled=True, dedicated=False).status_code, 400)
        self.assertEqual(self.save().status_code, 200)
        with patch("requests.Session.request") as network:
            response = self.client.post("/api/siem/connection/test/", {}, format="json")
            self.assertEqual(response.status_code, 400)
            network.assert_not_called()

    def test_certificate_names_support_docker_endpoints_and_preserve_identity(self):
        remote_name = self.save(indexer_tls_server_name="wazuh.indexer")
        self.assertEqual(remote_name.status_code, 200, remote_name.data)
        self.assertEqual(self.save(indexer_url="https://localhost:19200", indexer_tls_server_name="https://invalid:443").status_code, 400)
        response = self.save(manager_url="https://localhost:15500", indexer_url="https://localhost:19200",
            manager_tls_server_name="localhost", indexer_tls_server_name="wazuh.indexer")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['indexer_tls_server_name'], 'wazuh.indexer')
        changed = self.save(manager_url="https://localhost:15500", indexer_url="https://localhost:19200",
            manager_tls_server_name="localhost", indexer_tls_server_name="different.example.test",
            manager_password="", indexer_password="")
        self.assertEqual(changed.status_code, 400)
        self.assertIn('indexer_password', changed.data)

    def test_profiles_keep_separate_settings_and_switch_only_the_active_profile(self):
        created = self.save()
        self.assertEqual(created.status_code, 200, created.data)
        original_id = created.data["id"]
        second = self.client.post("/api/siem/connection/profiles/",
            {"name": "Production Docker", "deployment_type": "same_host"}, format="json")
        self.assertEqual(second.status_code, 201, second.data)
        self.assertFalse(second.data["is_active"])
        self.assertEqual(second.data["manager_url"], "https://single-node-wazuh.manager-1:55000")
        self.assertEqual(second.data["manager_tls_server_name"], "localhost")
        self.assertEqual(second.data["indexer_tls_server_name"], "wazuh.indexer")
        first_profile = WazuhConnection.objects.get(pk=original_id)
        docker_profile = WazuhConnection.objects.get(pk=second.data["id"])
        self.assertEqual(first_profile.source_namespace, docker_profile.source_namespace)
        saved = self.save(manager_url="https://localhost:15500", indexer_url="https://localhost:19200",
            manager_user="tunnel-reader", indexer_user="tunnel-indexer")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["id"], original_id)
        self.assertEqual(saved.data["manager_user"], "tunnel-reader")

        activated = self.client.post(f"/api/siem/connection/profiles/{second.data['id']}/activate/", {}, format="json")
        self.assertEqual(activated.status_code, 200, activated.data)
        self.assertTrue(activated.data["is_active"])
        current = self.client.get("/api/siem/connection/")
        self.assertEqual(current.status_code, 200, current.data)
        self.assertEqual(current.data["id"], second.data["id"])
        self.assertEqual(current.data["manager_user"], "")
        profiles = self.client.get("/api/siem/connection/profiles/")
        self.assertEqual(profiles.data["active_profile_id"], second.data["id"])
        self.assertEqual(sum(profile["is_active"] for profile in profiles.data["profiles"]), 1)

    def test_profiles_are_tenant_scoped_and_reject_duplicate_names(self):
        self.assertEqual(self.save().status_code, 200)
        duplicate = self.client.post("/api/siem/connection/profiles/",
            {"name": "default", "deployment_type": "custom"}, format="json")
        self.assertEqual(duplicate.status_code, 400)
        foreign = WazuhConnection.objects.create(tenant=self.other, name="Other")
        response = self.client.post(f"/api/siem/connection/profiles/{foreign.pk}/activate/", {}, format="json")
        self.assertEqual(response.status_code, 404)

    def test_connection_can_be_saved_without_service_credentials_before_ssh_setup(self):
        response = self.client.put("/api/siem/connection/", {
            "manager_url": "https://localhost:15500", "indexer_url": "https://localhost:19200",
            "manager_tls_server_name": "localhost", "indexer_tls_server_name": "wazuh.indexer",
            "dedicated": True, "enabled": False, "ca_certificate": "",
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["manager_user"], "")
        self.assertFalse(response.data["manager_password_configured"])

    def test_saved_configuration_probes_manager_and_indexer_without_environment_json(self):
        self.assertEqual(self.save(enabled=True).status_code, 200)
        login = Mock(status_code=200, text="synthetic.jwt.token")
        inventory = Mock(status_code=200)
        inventory.json.return_value = {"error": 0, "data": {"affected_items": []}}
        alerts = Mock(status_code=200)
        alerts.json.return_value = {"hits": {"hits": []}}
        with patch("requests.Session.request", side_effect=[login, inventory, alerts]) as network:
            response = self.client.post("/api/siem/connection/test/", {}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertTrue(response.data["ok"])
            self.assertEqual(network.call_count, 3)
            self.assertEqual(network.call_args_list[0].kwargs["auth"], ("inventory-reader", "manager-test-password"))
            self.assertEqual(network.call_args_list[2].kwargs["auth"], ("alert-reader", "indexer-test-password"))
            for call in network.call_args_list:
                self.assertIs(call.kwargs["verify"], True)
                self.assertIs(call.kwargs["allow_redirects"], False)
        self.assertEqual(WazuhConnection.objects.get(tenant=self.tenant).last_test_status, "success")

    def test_failed_test_is_actionable_and_redacts_remote_response_details(self):
        self.assertEqual(self.save(enabled=True).status_code, 200)
        response = Mock(status_code=401)
        response.raise_for_status.side_effect = requests.HTTPError("secret remote body manager-test-password", response=response)
        with patch("requests.Session.request", return_value=response):
            result = self.client.post("/api/siem/connection/test/", {}, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertFalse(result.data["ok"])
        self.assertIn("HTTP 401", result.data["message"])
        self.assertNotIn("manager-test-password", json.dumps(result.data, default=str))
        self.assertEqual(WazuhConnection.objects.get(tenant=self.tenant).last_test_status, "failed")
