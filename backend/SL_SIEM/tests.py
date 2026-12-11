"""Same security/workflow acceptance suite runs in ERP and isolated SIEM exports."""
from io import StringIO
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.test import TestCase, SimpleTestCase, override_settings
from rest_framework.test import APIClient

from Platform_Core.models import AuditEventLog, ModuleDefinition, OrganizationMembership, Tenant, TenantModuleActivation, TenantUserProfile
from SL_SIEM.models import DetectionRule, Endpoint, Incident, IncidentNote, SecurityAlert, SecurityEvent, VulnerabilityFinding
from SL_SIEM.services import evaluate_rules, generate_simulation


@override_settings(SL_PRODUCT_LICENSE_REQUIRED=False)
class SiemAcceptanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.module, _ = ModuleDefinition.objects.get_or_create(slug="siem", defaults={"name": "SL SIEM", "category": "shared"})
        cls.tenant = Tenant.objects.create(code="siem-alpha", name="Alpha security lab", status="active")
        cls.other = Tenant.objects.create(code="siem-beta", name="Beta security lab", status="active")
        for tenant in (cls.tenant, cls.other):
            TenantModuleActivation.objects.create(tenant=tenant, module=cls.module, status="enabled")
            generate_simulation(tenant, count=24)
        cls.user = get_user_model().objects.create_user(username="siem.alpha")
        cls.membership = OrganizationMembership.objects.create(user=cls.user, tenant=cls.tenant,
            is_org_admin=True, is_default=True, role="owner")
        cls.root = get_user_model().objects.create_user(username="siem.root", is_superuser=True, is_staff=True)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_authentication_and_no_global_superuser_data_access(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get("/api/siem/events/").status_code, (401, 403))
        self.client.force_authenticate(self.root)
        self.assertEqual(self.client.get("/api/siem/events/").status_code, 403)

    def test_lists_dashboard_and_exports_are_tenant_scoped(self):
        events = self.client.get("/api/siem/events/")
        self.assertEqual(events.status_code, 200, events.data)
        self.assertEqual(events.data["count"], 24)
        self.assertTrue(all("SIEM-ALPHA" in row["hostname"] for row in events.data["results"]))
        dashboard = self.client.get("/api/siem/dashboard/")
        self.assertEqual(dashboard.status_code, 200, dashboard.data)
        self.assertEqual(dashboard.data["metrics"]["events"], 24)
        self.assertEqual(dashboard.data["metrics"]["endpoints"], 24)
        self.assertEqual(sum(row["count"] for row in dashboard.data["severity"]), 24)
        exported = self.client.get("/api/siem/events/export/")
        self.assertEqual(exported.status_code, 200)
        self.assertNotIn(b"Beta security lab", exported.content)
        self.assertEqual(len(exported.content.decode().splitlines()), 25)

    def test_dashboard_ignores_event_sort_when_filtering_register_metrics(self):
        response = self.client.get("/api/siem/dashboard/?source=simulation&ordering=-timestamp")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["metrics"]["events"], 24)
        self.assertEqual(response.data["metrics"]["endpoints"], 24)

    def test_foreign_identifiers_and_tenant_parameters_are_rejected(self):
        event = SecurityEvent.objects.filter(tenant=self.other).first()
        alert = SecurityAlert.objects.filter(tenant=self.other).first()
        self.assertEqual(self.client.get(f"/api/siem/events/{event.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/siem/alerts/{alert.pk}/").status_code, 404)
        self.assertEqual(self.client.post("/api/siem/incidents/", {"alert_id": str(alert.pk)}, format="json").status_code, 404)
        self.assertEqual(self.client.get("/api/siem/events/?tenant_code=siem-beta").status_code, 403)

    def test_revoked_membership_cannot_fall_back_to_legacy_profile(self):
        TenantUserProfile.objects.create(user=self.user, tenant=self.tenant, is_tenant_admin=True)
        self.membership.is_active = False
        self.membership.save()
        self.assertEqual(self.client.get("/api/siem/dashboard/").status_code, 403)

    def test_disabled_organization_and_module_are_denied(self):
        self.tenant.status = "suspended"
        self.tenant.save()
        self.assertEqual(self.client.get("/api/siem/events/").status_code, 403)
        self.tenant.status = "active"
        self.tenant.save()
        TenantModuleActivation.objects.filter(tenant=self.tenant).update(status="disabled")
        self.assertEqual(self.client.get("/api/siem/events/").status_code, 403)

    def test_expired_module_activation_is_denied(self):
        from datetime import timedelta
        from django.utils import timezone
        TenantModuleActivation.objects.filter(tenant=self.tenant).update(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get("/api/siem/events/").status_code, 403)

    def test_read_only_role_cannot_generate_change_rules_or_open_incidents(self):
        reader = get_user_model().objects.create_user(username="siem.reader")
        role = Group.objects.create(name=f"tenant:{self.tenant.pk}:SIEM auditor")
        role.permissions.set(Permission.objects.filter(content_type__app_label="SL_SIEM", codename__startswith="view_"))
        reader.groups.add(role)
        OrganizationMembership.objects.create(user=reader, tenant=self.tenant, is_default=True,
            role_group_name=role.name, active_role_group_name=role.name)
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get("/api/siem/dashboard/").status_code, 200)
        self.assertEqual(self.client.post("/api/siem/simulation/", {}, format="json").status_code, 403)
        alert = SecurityAlert.objects.filter(tenant=self.tenant).first()
        self.assertEqual(self.client.post("/api/siem/incidents/", {"alert_id": str(alert.pk)}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/siem/rules/{alert.rule_id}/", {"enabled": False}, format="json").status_code, 403)

    def test_detection_evidence_deduplication_and_tenant_boundary(self):
        before = SecurityAlert.objects.count()
        self.assertEqual(evaluate_rules(self.tenant), 0)
        self.assertEqual(SecurityAlert.objects.count(), before)
        alert = SecurityAlert.objects.get(tenant=self.tenant, rule__code="SL-AUTH-001")
        self.assertGreaterEqual(alert.evidence.count(), 8)
        self.assertFalse(alert.evidence.exclude(tenant=self.tenant).exists())
        audit = AuditEventLog.objects.filter(model_label="SL_SIEM.SecurityAlert", event_type="m2m_add").first()
        self.assertIsNotNone(audit)
        self.assertTrue(all(isinstance(pk, str) for pk in audit.current_values["evidence"]))
        detail = self.client.get(f"/api/siem/alerts/{alert.pk}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertGreaterEqual(len(detail.data["events"]), 8)

    def test_incident_creation_is_idempotent_and_lifecycle_requires_notes(self):
        alert = SecurityAlert.objects.filter(tenant=self.tenant).first()
        response = self.client.post("/api/siem/incidents/", {"alert_id": str(alert.pk)}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        incident_id = response.data["id"]
        replay = self.client.post("/api/siem/incidents/", {"alert_id": str(alert.pk)}, format="json")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(Incident.objects.filter(tenant=self.tenant).count(), 1)
        path = f"/api/siem/incidents/{incident_id}/"
        self.assertEqual(self.client.patch(path, {"status": "closed", "note": "Skip stages"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(path, {"status": "triage"}, format="json").status_code, 400)
        updated = self.client.patch(path, {"status": "triage", "note": "Reviewed source evidence."}, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(IncidentNote.objects.filter(incident_id=incident_id).count(), 2)
        self.assertEqual(self.client.patch(f"/api/siem/alerts/{alert.pk}/", {"status": "dismissed"}, format="json").status_code, 400)

    def test_search_filters_pagination_and_export_formula_protection(self):
        result = self.client.get("/api/siem/events/?search=lab.analyst&severity=medium&page_size=5")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertGreaterEqual(result.data["count"], 8)
        self.assertEqual(len(result.data["results"]), 5)
        self.assertIsNotNone(result.data["next"])
        self.assertEqual(self.client.get("/api/siem/events/?hours=-1").status_code, 400)
        event = SecurityEvent.objects.filter(tenant=self.tenant).first()
        SecurityEvent.objects.filter(pk=event.pk).update(description="=HYPERLINK(unsafe)")
        content = self.client.get("/api/siem/events/export/").content.decode()
        self.assertIn("'=HYPERLINK(unsafe)", content)

    def test_advanced_event_filters_apply_to_stored_records(self):
        event = SecurityEvent.objects.filter(tenant=self.tenant).select_related("endpoint").first()
        start = (event.timestamp - timedelta(seconds=1)).isoformat()
        end = (event.timestamp + timedelta(seconds=1)).isoformat()
        response = self.client.get("/api/siem/events/", {
            "start": start,
            "end": end,
            "category": event.category,
            "agent_id": event.endpoint.agent_id,
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn(str(event.pk), [str(row["id"]) for row in response.data["results"]])
        invalid_range = self.client.get("/api/siem/events/", {
            "start": end,
            "end": start,
        })
        self.assertEqual(invalid_range.status_code, 400)

    def test_advanced_filters_apply_to_each_security_register(self):
        endpoint = Endpoint.objects.filter(tenant=self.tenant, is_synthetic=True).first()
        endpoint_result = self.client.get("/api/siem/endpoints/", {
            "agent_id": endpoint.agent_id,
            "department": endpoint.department,
            "ip_address": str(endpoint.ip_address),
        })
        self.assertEqual(endpoint_result.status_code, 200, endpoint_result.data)
        self.assertIn(str(endpoint.pk), [str(row["id"]) for row in endpoint_result.data["results"]])

        alert = SecurityAlert.objects.filter(tenant=self.tenant, is_synthetic=True).select_related("rule", "endpoint").first()
        self.assertIsNotNone(alert)
        alert_result = self.client.get("/api/siem/alerts/", {
            "agent_id": alert.endpoint.agent_id,
            "category": alert.rule.category,
            "rule_code": alert.rule.code,
        })
        self.assertEqual(alert_result.status_code, 200, alert_result.data)
        self.assertIn(str(alert.pk), [str(row["id"]) for row in alert_result.data["results"]])

        rule = DetectionRule.objects.filter(tenant=self.tenant, is_synthetic=True).first()
        rule_result = self.client.get("/api/siem/rules/", {
            "rule_code": rule.code,
            "enabled": str(rule.enabled).lower(),
        })
        self.assertEqual(rule_result.status_code, 200, rule_result.data)
        self.assertIn(str(rule.pk), [str(row["id"]) for row in rule_result.data["results"]])

        finding = VulnerabilityFinding.objects.filter(tenant=self.tenant, is_synthetic=True).select_related("endpoint").first()
        finding_result = self.client.get("/api/siem/vulnerabilities/", {
            "reference": finding.reference,
            "software": finding.software,
            "agent_id": finding.endpoint.agent_id,
        })
        self.assertEqual(finding_result.status_code, 200, finding_result.data)
        self.assertIn(str(finding.pk), [str(row["id"]) for row in finding_result.data["results"]])

    def test_simulation_changes_only_its_own_organization(self):
        before = SecurityEvent.objects.filter(tenant=self.other).count()
        result = self.client.post("/api/siem/simulation/", {"count": 8, "scenario": "brute_force"}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["events_created"], 8)
        self.assertEqual(SecurityEvent.objects.filter(tenant=self.other).count(), before)
        self.assertFalse(SecurityEvent.objects.filter(tenant=self.tenant, is_synthetic=False).exists())
        self.assertEqual(self.client.post("/api/siem/simulation/", {"count": 100000}, format="json").status_code, 400)

    def test_seed_command_is_repeatable_and_creates_no_password(self):
        before_users = get_user_model().objects.count()
        for _ in range(2):
            call_command("seed_siem", tenant_code="siem-alpha", tenant_name="Alpha", stdout=StringIO())
        self.assertEqual(get_user_model().objects.count(), before_users)
        self.assertEqual(SecurityEvent.objects.filter(tenant=self.tenant).count(), 24)

    def test_pdf_report_contains_only_filtered_active_tenant_data(self):
        from io import BytesIO
        from pypdf import PdfReader
        response = self.client.get("/api/siem/events/export/?download=pdf&severity=medium&search=lab.analyst")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        reader = PdfReader(BytesIO(response.content))
        text = "\n".join(page.extract_text() for page in reader.pages)
        self.assertIn("Alpha security lab", text)
        self.assertNotIn("Beta security lab", text)
        self.assertIn("SIMULATION REPORT", text)
        self.assertIn("lab.analyst", response.request["QUERY_STRING"])
        self.assertNotIn("Example Database", text)
        self.assertGreaterEqual(len(reader.pages), 1)

    def test_register_search_sort_and_exports_share_filters(self):
        response = self.client.get("/api/siem/endpoints/?search=ALPHA-001&ordering=hostname")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        exported = self.client.get("/api/siem/events/export/?dataset=endpoints&search=ALPHA-001&ordering=hostname")
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(len(exported.content.decode().splitlines()), 2)
        self.assertNotIn("ALPHA-002", exported.content.decode())
        self.assertEqual(self.client.get("/api/siem/endpoints/?ordering=tenant__name").status_code, 400)
        self.assertEqual(self.client.get("/api/siem/events/export/?dataset=unknown").status_code, 400)

    def test_endpoint_only_report_permission_does_not_expose_events(self):
        reader = get_user_model().objects.create_user(username="siem.endpoint.auditor")
        role = Group.objects.create(name=f"tenant:{self.tenant.pk}:Endpoint report reader")
        role.permissions.add(Permission.objects.get(content_type__app_label="SL_SIEM", codename="view_endpoint"))
        reader.groups.add(role)
        OrganizationMembership.objects.create(user=reader, tenant=self.tenant, is_default=True,
            role_group_name=role.name, active_role_group_name=role.name)
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get("/api/siem/events/export/?dataset=endpoints&download=pdf").status_code, 200)
        self.assertEqual(self.client.get("/api/siem/events/export/?dataset=events&download=pdf").status_code, 403)

    def test_standalone_profile_excludes_business_apps(self):
        if settings.SL_PRODUCT_PROFILE != "siem":
            self.skipTest("Standalone-only boundary assertion.")
        self.assertEqual(set(settings.SL_PRODUCT_APPS), {"Platform_Core", "SL_SIEM"})
        self.assertEqual(self.client.get("/api/records/documents/").status_code, 404)
        self.assertEqual(self.client.get("/api/projects/projects/").status_code, 404)


class WazuhProviderTests(SimpleTestCase):
    def config(self, **changes):
        import json
        config = {"enabled": True, "dedicated": True, "tenant_id": 12,
            "manager_url": "https://manager.example.test:55000", "indexer_url": "https://indexer.example.test:9200",
            "index_pattern": "wazuh-alerts-4.x-*", "manager_user_env": "SIEM_TEST_MANAGER_USER",
            "manager_password_env": "SIEM_TEST_MANAGER_PASSWORD", "indexer_user_env": "SIEM_TEST_INDEXER_USER",
            "indexer_password_env": "SIEM_TEST_INDEXER_PASSWORD"}
        config.update(changes)
        return {"SIEM_WAZUH_CONNECTIONS": json.dumps({"lab": config}), "SIEM_TEST_MANAGER_USER": "test-user",
            "SIEM_TEST_MANAGER_PASSWORD": "test-password", "SIEM_TEST_INDEXER_USER": "test-user",
            "SIEM_TEST_INDEXER_PASSWORD": "test-password"}

    def test_disabled_or_wrong_tenant_client_never_connects(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch
        from django.core.exceptions import ImproperlyConfigured
        from SL_SIEM.providers import WazuhProvider
        for config in ({"SIEM_WAZUH_CONNECTIONS": "{}"}, self.config(tenant_id=99), self.config(dedicated=False), self.config(manager_url="http://manager.example.test")):
            with patch.dict(os.environ, config), patch("requests.Session.request") as network:
                with self.assertRaises(ImproperlyConfigured):
                    WazuhProvider(SimpleNamespace(code="lab", pk=12))
                network.assert_not_called()

    def test_read_only_requests_enforce_tls_timeouts_and_pagination(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch, Mock
        from django.utils import timezone
        from SL_SIEM.providers import WazuhProvider
        login = Mock(status_code=200, text="synthetic-test-jwt")
        agents = Mock(status_code=200)
        agents.json.return_value = {"data": {"affected_items": []}}
        alerts = Mock(status_code=200)
        alerts.json.return_value = {"hits": {"hits": []}}
        with patch.dict(os.environ, self.config()), patch("requests.Session.request", side_effect=[login, agents, alerts]) as network:
            provider = WazuhProvider(SimpleNamespace(code="lab", pk=12))
            provider.agents(limit=1)
            provider.search_alerts(start=timezone.now(), end=timezone.now(), limit=1)
            self.assertEqual(network.call_count, 3)
            for call in network.call_args_list:
                self.assertIs(call.kwargs["verify"], True)
                self.assertIs(call.kwargs["allow_redirects"], False)
                self.assertEqual(call.kwargs["timeout"], (5, 20))
            self.assertEqual(network.call_args_list[0].args[0], "POST")
            self.assertTrue(network.call_args_list[2].args[1].endswith("/wazuh-alerts-4.x-*/_search"))
            with self.assertRaises(ValueError):
                provider.agents(limit=10000)
