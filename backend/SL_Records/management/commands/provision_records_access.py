"""Provision standalone EDRMS QA accounts without importing ERP demo data."""
import json
import os
import secrets
import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from Platform_Core.audit import log_business_event
from Platform_Core.models import OrganizationMembership, Tenant, TenantBranch, TenantUserProfile, TenantSubscription


class Command(BaseCommand):
    help = "Create standalone EDRMS QA users and a local installation superuser; preserve existing passwords and roles."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--owner', required=True)
        parser.add_argument('--username-prefix', required=True)
        parser.add_argument('--branch-id', type=int)
        parser.add_argument('--superuser-username', default='slabs')
        parser.add_argument('--credentials-file', required=True, type=Path)
        parser.add_argument('--remove-legacy-roles', action='store_true')

    def handle(self, *args, **options):
        if settings.SL_PRODUCT_PROFILE != 'edrms':
            raise CommandError('This command is restricted to standalone EDRMS. ERP roles were not changed.')
        destination = options['credentials_file'].resolve()
        if not destination.parent.is_dir() or destination.is_symlink():
            raise CommandError('Choose a credentials file in an existing private directory.')
        intermediate = destination.with_name('.edrms-users-'+uuid.uuid4().hex+'.json')
        wrote_destination = False
        try:
            with transaction.atomic():
                tenant = Tenant.objects.select_for_update().get(code=options['tenant'], is_active=True)
                owner = get_user_model().objects.get(username=options['owner'], is_active=True)
                if not OrganizationMembership.objects.filter(tenant=tenant, user=owner, is_active=True, is_org_admin=True).exists():
                    raise CommandError('The owner must be an active administrator of this organization.')
                branches = TenantBranch.objects.filter(tenant=tenant, is_active=True)
                if options['branch_id']:
                    branches = branches.filter(pk=options['branch_id'])
                if branches.count() != 1:
                    raise CommandError('Select one existing active branch with --branch-id.')
                branch = branches.get()
                username = options['superuser_username'].strip()
                if not username:
                    raise CommandError('Choose the installation superuser username.')
                existing = get_user_model().objects.filter(username=username).first()
                if existing and not (existing.is_superuser and existing.is_staff and existing.is_active):
                    raise CommandError('The requested superuser username already belongs to another or inactive account. No account was promoted.')
                removed = []
                if options['remove_legacy_roles']:
                    for group in Group.objects.filter(name__in=['Finance', 'Operator']):
                        references = OrganizationMembership.objects.filter(Q(role_group_name=group.name) | Q(active_role_group_name=group.name))
                        related = [getattr(group, relation.get_accessor_name()) for relation in Group._meta.related_objects]
                        if references.exists() or any(manager.exists() for manager in related):
                            raise CommandError(f'Legacy role {group.name} is in use. Review its assignments before removal; no changes were applied.')
                        removed.append(group.name)
                        group.delete()
                call_command('seed_records_roles', tenant=tenant.code, owner=owner.username,
                    with_demo_users=True, username_prefix=options['username_prefix'], branch_id=branch.pk,
                    credentials_file=intermediate, stdout=self.stdout)
                credentials = json.loads(intermediate.read_text())['users'] if intermediate.exists() else []
                if existing is None:
                    subscription = TenantSubscription.objects.filter(tenant=tenant, status__in=['active', 'trial', 'grace']).select_related('plan').first()
                    if subscription and subscription.plan.max_users and OrganizationMembership.objects.filter(tenant=tenant, is_active=True, user__is_active=True).count() + 1 > subscription.plan.max_users:
                        raise CommandError('The installation administrator would exceed the current user allowance.')
                    password = secrets.token_urlsafe(24)
                    user = get_user_model().objects.create_superuser(username=username,
                        email=f'{username}@example.invalid', password=password, first_name='SLabs', last_name='Administrator')
                    group, _ = Group.objects.get_or_create(name='Superadmin')
                    user.groups.add(group)
                    TenantUserProfile.objects.create(user=user, tenant=tenant, branch=branch, is_tenant_admin=True)
                    member = OrganizationMembership.objects.create(user=user, tenant=tenant, branch=branch,
                        is_org_admin=True, is_default=True, is_active=True, role='owner',
                        role_group_name=group.name, active_role_group_name=group.name)
                    member.branches.add(branch)
                    credentials.append({'username':username, 'initial_password':password,
                        'role':'Installation superuser', 'organization_code':tenant.code, 'branch':branch.name})
                if credentials:
                    if destination.exists():
                        raise CommandError('New accounts require a new credentials file. Existing credentials are never overwritten.')
                    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    wrote_destination = True
                    with os.fdopen(fd, 'w', encoding='utf-8') as file:
                        json.dump({'note':'Private initial QA credentials. Change passwords through Profile. Replace placeholder emails before normal use. The installation superuser is local and does not administer the SaaS authority.', 'users':credentials}, file, indent=2)
                log_business_event(event_group='system', event_type='records_access_provisioned', tenant=tenant,
                    actor=owner, obj=tenant, note='Provisioned standalone EDRMS access.',
                    metadata={'accounts_created':len(credentials), 'legacy_roles_removed':removed})
            self.stdout.write(self.style.SUCCESS(f'Standalone EDRMS access ready. {len(credentials)} accounts created; legacy roles removed: {", ".join(removed) or "none present"}. Existing passwords preserved.'))
            if credentials:
                self.stdout.write('Initial credentials saved privately; no passwords were printed or emailed.')
        except (Tenant.DoesNotExist, get_user_model().DoesNotExist) as exc:
            raise CommandError('Choose an existing active organization and administrator.') from exc
        except Exception:
            if wrote_destination:
                destination.unlink(missing_ok=True)
            raise
        finally:
            intermediate.unlink(missing_ok=True)
