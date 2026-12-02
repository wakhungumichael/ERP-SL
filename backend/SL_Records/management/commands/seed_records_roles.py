"""Provision tenant-scoped EDRMS roles and optional named demo accounts."""
import json
import os
import re
import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from Platform_Core.audit import log_business_event
from Platform_Core.models import (OrganizationMembership, OrganizationBranchRoleAssignment,
    Tenant, TenantBranch, TenantSubscription, TenantUserProfile)
from Platform_Core.platform import get_active_tenant_module_slugs
from SL_Records.roles import ROLE_SPECS


class Command(BaseCommand):
    help = "Create tenant-scoped EDRMS starter roles; optionally add demo users with unique generated passwords. Never resets existing users or role edits."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--owner", required=True, help="Existing active administrator of this organization.")
        parser.add_argument("--with-demo-users", action="store_true")
        parser.add_argument("--username-prefix", help="Example: ksb produces ksb_author, ksb_reader, etc.")
        parser.add_argument("--branch-id", type=int)
        parser.add_argument("--credentials-file", type=Path, help="New private local JSON file for initial credentials; no passwords are printed or emailed.")

    def handle(self, *args, **options):
        credential_path = None
        created_file = False
        try:
            with transaction.atomic():
                tenant = Tenant.objects.select_for_update().get(code=options["tenant"], is_active=True)
                owner = get_user_model().objects.get(username=options["owner"], is_active=True)
                if not OrganizationMembership.objects.filter(tenant=tenant, user=owner, is_active=True, is_org_admin=True).exists():
                    raise CommandError("The owner must be an active administrator of this organization.")
                if not {"records", "platform-core"}.issubset(get_active_tenant_module_slugs(tenant)):
                    raise CommandError("Enable EDRMS and Platform Core through normal module administration first.")
                branch, new_names = None, []
                prefix = str(options.get("username_prefix") or "")
                if options["with_demo_users"]:
                    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", prefix):
                        raise CommandError("Choose a lowercase username prefix of up to 80 letters/digits, hyphens or underscores.")
                    branch = TenantBranch.objects.filter(tenant=tenant, is_active=True, pk=options.get("branch_id")).first()
                    if branch is None:
                        raise CommandError("Choose an existing active organization branch with --branch-id.")
                    for code, (label, _) in ROLE_SPECS.items():
                        username = f"{prefix}_{code}"
                        existing = get_user_model().objects.filter(username=username).first()
                        if existing:
                            if not OrganizationMembership.objects.filter(user=existing, tenant=tenant).exists() or not existing.groups.filter(name=f"tenant:{tenant.pk}:{label}").exists():
                                raise CommandError(f"Username collision: {username}. No existing account was reassigned.")
                        else:
                            new_names.append(username)
                    subscription = TenantSubscription.objects.filter(tenant=tenant, status__in=["active", "trial", "grace"]).select_related("plan").first()
                    members = OrganizationMembership.objects.filter(tenant=tenant, is_active=True, user__is_active=True).count()
                    if subscription and subscription.plan.max_users and members + len(new_names) > subscription.plan.max_users:
                        raise CommandError("New users would exceed the current plan's user allowance.")
                    if new_names:
                        if not options.get("credentials_file"):
                            raise CommandError("Provide --credentials-file for newly generated passwords.")
                        credential_path = options["credentials_file"].resolve()
                        if credential_path.exists() or not credential_path.parent.is_dir():
                            raise CommandError("Credentials require a new file in an existing private directory; existing files are never overwritten.")

                # Reuse the same module-bound permission catalogue exposed to tenant administrators.
                from Platform_API.modules.platform.views import _tenant_manageable_permissions_queryset
                allowed = set(_tenant_manageable_permissions_queryset(tenant).values_list("pk", flat=True))
                created_roles, created_users, credentials = 0, 0, []
                for code, (label, names) in ROLE_SPECS.items():
                    permissions = []
                    for name in sorted(names):
                        app, codename = name.split(".", 1)
                        permission = Permission.objects.filter(content_type__app_label=app, codename=codename).first()
                        if permission is None or permission.pk not in allowed:
                            raise CommandError(f"Required tenant-manageable permission is unavailable: {name}")
                        permissions.append(permission)
                    group, made = Group.objects.get_or_create(name=f"tenant:{tenant.pk}:{label}")
                    if made:
                        group.permissions.set(permissions)
                        created_roles += 1
                    if not options["with_demo_users"]:
                        continue
                    username = f"{prefix}_{code}"
                    if username not in new_names:
                        continue
                    password = secrets.token_urlsafe(24)
                    user = get_user_model().objects.create_user(username=username, password=password,
                        email=f"{username}@example.invalid", first_name="Demo", last_name=label.replace("EDRMS ", ""),
                        is_active=True, is_staff=False, is_superuser=False)
                    user.groups.add(group)
                    TenantUserProfile.objects.create(user=user, tenant=tenant, branch=branch, is_tenant_admin=False, job_title=f"[DEMO] {label}")
                    membership = OrganizationMembership.objects.create(user=user, tenant=tenant, branch=branch,
                        role="member", role_group_name=group.name, active_role_group_name=group.name,
                        is_default=True, is_active=True, is_org_admin=False, job_title=f"[DEMO] {label}")
                    membership.branches.add(branch)
                    OrganizationBranchRoleAssignment.objects.create(membership=membership, branch=branch, role_group=group)
                    credentials.append({"username":username, "initial_password":password, "role":label,
                        "organization":tenant.name, "organization_code":tenant.code, "branch":branch.name})
                    created_users += 1
                if credentials:
                    # Exclusive creation prevents accidental credential replacement. On
                    # Windows the containing directory's ACL also controls visibility.
                    fd = os.open(credential_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    created_file = True
                    with os.fdopen(fd, "w", encoding="utf-8") as file:
                        json.dump({"note":"Local demonstration accounts. Change initial passwords through Profile before broader use. No forced-change mechanism is implied.",
                                   "users":credentials}, file, indent=2)
                log_business_event(event_group="system", event_type="records_roles_seeded", tenant=tenant, actor=owner,
                    obj=tenant, note="Provisioned EDRMS starter responsibilities.",
                    metadata={"roles_created":created_roles, "users_created":created_users, "demo_accounts":bool(options["with_demo_users"])})
        except Exception as exc:
            if created_file and credential_path:
                credential_path.unlink(missing_ok=True)
            if isinstance(exc, (Tenant.DoesNotExist, get_user_model().DoesNotExist)):
                raise CommandError("Choose an existing active organization and administrator.") from exc
            raise
        self.stdout.write(self.style.SUCCESS(f"{created_roles} roles and {created_users} demo users created for {tenant.name}. Existing role edits, accounts and passwords preserved."))
        if created_file:
            self.stdout.write("Initial credentials saved to the requested private file; no email was sent.")
