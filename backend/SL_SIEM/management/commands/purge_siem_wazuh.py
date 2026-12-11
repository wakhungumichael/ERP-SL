from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from Platform_Core.audit import log_business_event
from Platform_Core.models import Tenant
from SL_SIEM.models import SecurityEvent


class Command(BaseCommand):
    help = 'Preview or purge old unalerted Wazuh observations while preserving analyst evidence.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--days', type=int, default=365)
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        if options['days'] < 1:
            raise CommandError('--days must be at least 1.')
        tenant = Tenant.objects.filter(
            code=options['tenant_code'], is_active=True, status='active'
        ).first()
        if not tenant:
            raise CommandError('Active organization not found.')
        cutoff = timezone.now() - timedelta(days=options['days'])

        def eligible():
            return SecurityEvent.objects.filter(
                tenant=tenant,
                provider='wazuh',
                is_synthetic=False,
                timestamp__lt=cutoff,
            ).exclude(alerts__isnull=False)

        count = eligible().count()
        if not options['apply']:
            self.stdout.write(
                f'Preview: {count} unalerted Wazuh observations older than {options["days"]} days '
                'are eligible. Alert evidence is preserved. Use --apply to delete these records; no records were changed.'
            )
            return
        with transaction.atomic():
            locked_tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
            deleted, _ = eligible().delete()
            log_business_event(
                event_group='siem',
                event_type='siem.wazuh.retention_purged',
                tenant=locked_tenant,
                actor=None,
                metadata={'days': options['days'], 'records_deleted': deleted},
                note='Purged old unalerted Wazuh observations; analyst-linked alert evidence was retained.',
            )
        self.stdout.write(self.style.SUCCESS(f'Purged {deleted} old unalerted Wazuh observation(s).'))
