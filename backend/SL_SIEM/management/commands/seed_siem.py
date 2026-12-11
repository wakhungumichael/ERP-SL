from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from Platform_Core.models import Tenant, TenantModuleActivation, ModuleDefinition, OrganizationMembership
from SL_SIEM.models import SecurityEvent
from SL_SIEM.provisioning import configure_navigation
from SL_SIEM.services import generate_simulation


class Command(BaseCommand):
    help = "Create explicitly synthetic SIEM data and enable SIEM for selected demonstration organizations. No passwords are created."

    def add_arguments(self, parser):
        parser.add_argument("--tenant-code", default="afa")
        parser.add_argument("--tenant-name", default="Agriculture and Food Authority")
        parser.add_argument("--admin", help="Existing username to authorize as an organization administrator.")
        parser.add_argument("--demo-tenants", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        user = None
        if options["admin"]:
            user = get_user_model().objects.filter(username=options["admin"], is_active=True).first()
            if not user:
                raise CommandError("The specified active user does not exist. Create a user through the shared platform first.")
        configure_navigation()
        module = ModuleDefinition.objects.get(slug="siem")
        tenants = [(options["tenant_code"], options["tenant_name"])]
        if options["demo_tenants"]:
            tenants += [("siakora-siem-demo", "Siakora Labs Limited — SIEM Demo"), ("enterprise-siem-demo", "Demo Enterprise — SIEM Demo")]
        for code, name in tenants:
            tenant, fresh = Tenant.objects.get_or_create(code=code, defaults={"name": name, "status": "active"})
            if not tenant.is_active or tenant.status != "active":
                raise CommandError(f"Organization {code} is inactive; no status was changed.")
            for shared_module in ModuleDefinition.objects.filter(slug__in=["platform-core", "siem"]):
                TenantModuleActivation.objects.update_or_create(tenant=tenant, module=shared_module, defaults={"status": "enabled"})
            if user:
                membership, created = OrganizationMembership.objects.get_or_create(user=user, tenant=tenant, defaults={
                    "is_org_admin": True, "role": "owner", "is_default": not user.organization_memberships.filter(is_active=True, is_default=True).exists()})
                if not created and not membership.is_active:
                    raise CommandError(f"User membership in {code} is inactive; reactivate it through organization administration first.")
                if not membership.is_org_admin:
                    membership.is_org_admin = True
                    membership.save(update_fields=["is_org_admin", "updated_at"])
            result = generate_simulation(tenant) if not SecurityEvent.objects.filter(tenant=tenant, is_synthetic=True).exists() else {"events_created": 0, "already_seeded": True}
            self.stdout.write(self.style.SUCCESS(f"{code}: {result}"))
        self.stdout.write("Switch to an authorized organization in the ERP, then open /siem/overview. All generated security data is synthetic.")
