"""Provision a fresh product installation without importing optional modules."""
import getpass
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from Platform_Core.models import (OrganizationMembership, Tenant, TenantBranch,
    TenantSettings, TenantUserProfile, ModuleDefinition, TenantModuleActivation)
from Platform_Core.module_registry import sync_module_definitions


class Command(BaseCommand):
    help = "Create a new organization and its administrator in the selected product. Existing organizations are never overwritten."

    def add_arguments(self, parser):
        parser.add_argument("--organization-code", required=True)
        parser.add_argument("--organization-name", required=True)
        parser.add_argument("--admin-username", required=True)
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--noinput", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.utils.text import slugify
        code = options["organization_code"].strip()
        if not code or slugify(code) != code:
            raise CommandError("Use a lowercase organization code containing letters, numbers and hyphens.")
        if Tenant.objects.filter(code=code).exists():
            raise CommandError("This organization already exists; use the normal administration screens.")
        if get_user_model().objects.filter(username=options["admin_username"]).exists():
            raise CommandError("Choose a new administrator username. Existing accounts are never reassigned.")
        password = os.getenv("SL_BOOTSTRAP_PASSWORD")
        if not password:
            if options["noinput"]:
                raise CommandError("Supply SL_BOOTSTRAP_PASSWORD privately or run interactively.")
            password = getpass.getpass("New administrator password: ")
            if password != getpass.getpass("Repeat password: "):
                raise CommandError("Passwords do not match.")
        user = get_user_model()(username=options["admin_username"], email=options["admin_email"])
        validate_password(password, user)
        user.set_password(password)
        user.save()
        tenant = Tenant.objects.create(code=code, name=options["organization_name"], is_active=True, status="active")
        branch = TenantBranch.objects.create(tenant=tenant, name="Main", is_active=True)
        TenantSettings.objects.create(tenant=tenant, workspace_name=settings.SL_PRODUCT["name"])
        role, _ = Group.objects.get_or_create(name="Tenant Admin")
        user.groups.add(role)
        TenantUserProfile.objects.create(user=user, tenant=tenant, is_tenant_admin=True)
        OrganizationMembership.objects.create(user=user, tenant=tenant, branch=branch, is_org_admin=True,
            is_default=True, is_active=True, role="system_admin", role_group_name=role.name, active_role_group_name=role.name)
        sync_module_definitions()
        for module in ModuleDefinition.objects.filter(slug__in=settings.SL_PRODUCT_MODULES):
            TenantModuleActivation.objects.create(tenant=tenant, module=module, status="enabled")
        if "records" in settings.SL_PRODUCT_MODULES:
            call_command("seed_records", tenant=code, stdout=self.stdout)
            call_command("seed_records_roles", tenant=code, owner=user.username, stdout=self.stdout)
        self.stdout.write(self.style.SUCCESS(f"Created {settings.SL_PRODUCT['name']} organization {code}. No password was logged."))
