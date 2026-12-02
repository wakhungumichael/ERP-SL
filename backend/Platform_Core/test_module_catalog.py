from importlib import import_module
from io import StringIO
from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from Platform_Core.models import ModuleDefinition, PlanModule, SubscriptionPlan, Tenant, TenantModuleActivation, TenantSubscription
from Platform_Core.module_registry import get_discovered_module_definitions, sync_module_definitions
from Platform_Core.platform import get_active_tenant_module_slugs


class ModuleDiscoveryTests(SimpleTestCase):
    def test_projects_and_records_have_single_canonical_catalog_entries(self):
        modules = get_discovered_module_definitions()
        self.assertNotIn("projects", [item["slug"] for item in modules])
        for slug, name in [("projects-tasks", "Projects & Tasks"), ("records", "EDRMS")]:
            entries = [item for item in modules if item["slug"] == slug]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["name"], name)
            self.assertEqual(entries[0]["scope"], "organization")


class ModuleCatalogTests(TestCase):
    def setUp(self):
        sync_module_definitions()
        self.plan = SubscriptionPlan.objects.create(code="catalog-check", name="Catalog check")
        self.tenant = Tenant.objects.create(code="catalog-check", name="Catalog check")
        self.client = APIClient()
        self.client.force_authenticate(get_user_model().objects.create_superuser("catalog-check", "catalog@example.test", "testpassword"))

    def test_records_can_be_added_to_plan_and_synced_to_subscription(self):
        records = ModuleDefinition.objects.get(slug="records")
        listing = self.client.get("/api/platform/modules/", {"search": "records"})
        self.assertEqual(listing.status_code, 200)
        self.assertIn("records", [row["slug"] for row in listing.data["results"]])
        subscription = TenantSubscription.objects.create(tenant=self.tenant, plan=self.plan, status="trial")
        url = f"/api/platform/plans/{self.plan.pk}/modules/"
        response = self.client.post(url, {"module_id": records.pk, "is_enabled": True}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        activation = TenantModuleActivation.objects.get(tenant=self.tenant, module=records)
        self.assertEqual(activation.subscription_id, subscription.pk)
        self.assertEqual(activation.status, "trial")
        self.assertIn("records", get_active_tenant_module_slugs(self.tenant))
        self.assertEqual(self.client.delete(f"{url}{response.data['id']}/").status_code, 204)
        activation.refresh_from_db()
        self.assertEqual(activation.status, "disabled")

    def test_inactive_legacy_module_cannot_be_added_to_plan(self):
        legacy, _ = ModuleDefinition.objects.update_or_create(slug="projects", defaults={"name": "Projects", "is_active": False})
        response = self.client.post(f"/api/platform/plans/{self.plan.pk}/modules/", {"module_id": legacy.pk}, format="json")
        self.assertEqual(response.status_code, 400)
        sync_module_definitions()
        legacy.refresh_from_db()
        self.assertFalse(legacy.is_active)

    def test_reseeding_keeps_additional_records_and_project_plan_selections(self):
        call_command("seed_platform", stdout=StringIO())
        plan = SubscriptionPlan.objects.get(code="professional")
        for slug in ("records", "projects-tasks"):
            PlanModule.objects.update_or_create(plan=plan, module=ModuleDefinition.objects.get(slug=slug), defaults={"is_enabled": True})
        call_command("seed_platform", stdout=StringIO())
        self.assertEqual(PlanModule.objects.filter(plan=plan, module__slug__in=["records", "projects-tasks"], is_enabled=True).count(), 2)

    def test_legacy_access_is_preserved_and_migration_is_idempotent(self):
        legacy, _ = ModuleDefinition.objects.update_or_create(slug="projects", defaults={"name": "Projects", "is_active": True})
        canonical = ModuleDefinition.objects.get(slug="projects-tasks")
        PlanModule.objects.create(plan=self.plan, module=legacy, config={"source": "legacy"})
        subscription = TenantSubscription.objects.create(tenant=self.tenant, plan=self.plan, status="trial")
        TenantModuleActivation.objects.create(tenant=self.tenant, module=legacy, subscription=subscription, status="trial")
        migrate = import_module("Platform_Core.migrations.0079_consolidate_project_module").consolidate_projects
        editor = SimpleNamespace(connection=SimpleNamespace(alias="default"))
        migrate(apps, editor)
        migrate(apps, editor)
        self.assertTrue(PlanModule.objects.get(plan=self.plan, module=canonical).is_enabled)
        self.assertEqual(TenantModuleActivation.objects.get(tenant=self.tenant, module=canonical).status, "trial")
        self.assertFalse(PlanModule.objects.get(plan=self.plan, module=legacy).is_enabled)
        self.assertEqual(TenantModuleActivation.objects.get(tenant=self.tenant, module=legacy).status, "disabled")
        legacy.refresh_from_db()
        self.assertFalse(legacy.is_active)
