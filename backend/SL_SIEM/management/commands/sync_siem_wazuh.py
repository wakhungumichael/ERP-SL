import json
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from Platform_Core.models import Tenant
from SL_SIEM.ingestion import ImportUnavailable, sync_wazuh


class Command(BaseCommand):
    help = 'Import a bounded Wazuh alert window into ERP events and investigation alerts. No endpoint response actions.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--minutes', type=int, default=15)
        parser.add_argument('--maximum', type=int, default=1000)
        parser.add_argument('--incremental', action='store_true')
        parser.add_argument('--overlap-minutes', type=int, default=5)
        parser.add_argument('--retry-attempts', type=int, default=3)
        parser.add_argument('--backfill-start', help='Timezone-aware ISO-8601 start, e.g. 2026-12-01T00:00:00Z')
        parser.add_argument('--backfill-end', help='Timezone-aware ISO-8601 end')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        backfill = options['backfill_start'] or options['backfill_end']
        if backfill and (options['incremental'] or not options['backfill_start'] or not options['backfill_end']):
            raise CommandError('Provide both backfill endpoints, without --incremental.')
        if not 1 <= options['minutes'] <= 1440 or not 1 <= options['maximum'] <= 5000:
            raise CommandError('Minutes must be 1–1440 and maximum must be 1–5000.')
        if not 0 <= options['overlap_minutes'] <= 60 or not 1 <= options['retry_attempts'] <= 5:
            raise CommandError('Overlap must be 0–60 minutes and retry attempts 1–5.')
        start = parse_datetime(options['backfill_start']) if options['backfill_start'] else None
        end = parse_datetime(options['backfill_end']) if options['backfill_end'] else None
        if backfill and (
            start is None or end is None or timezone.is_naive(start) or timezone.is_naive(end)
            or start >= end or end > timezone.now() + timedelta(minutes=1)
        ):
            raise CommandError('Backfill endpoints must be timezone-aware, ordered ISO-8601 datetimes not in the future.')
        if not options['apply']:
            mode = 'the requested backfill range' if backfill else (
                'the next checkpointed incremental window' if options['incremental']
                else 'the last ' + str(options['minutes']) + ' minutes'
            )
            self.stdout.write(
                f'Preview: import {mode}, up to {options["maximum"]} Wazuh alert events per window, '
                f'with at most {options["retry_attempts"]} attempt(s). Use --apply to read Wazuh and save records. No requests were made.'
            )
            return
        tenant = Tenant.objects.filter(code=options['tenant_code'], is_active=True, status='active').first()
        if not tenant:
            raise CommandError('Active organization not found.')
        try:
            if backfill:
                aggregate = {'received': 0, 'events_created': 0, 'duplicates': 0, 'alerts_created': 0, 'endpoints_seen': 0}
                cursor = start
                while cursor < end:
                    window_end = min(cursor + timedelta(minutes=options['minutes']), end)
                    result = sync_wazuh(
                        tenant,
                        minutes=options['minutes'],
                        maximum=options['maximum'],
                        start=cursor,
                        end=window_end,
                        retry_attempts=options['retry_attempts'],
                    )
                    for key in aggregate:
                        aggregate[key] += result['counts'].get(key, 0)
                    cursor = window_end
                counts = aggregate
            else:
                result = sync_wazuh(
                    tenant,
                    minutes=options['minutes'],
                    maximum=options['maximum'],
                    incremental=options['incremental'],
                    overlap_minutes=options['overlap_minutes'],
                    retry_attempts=options['retry_attempts'],
                )
                counts = result['counts']
        except ImportUnavailable as error:
            raise CommandError(str(error)) from None
        self.stdout.write(self.style.SUCCESS('Wazuh alert import completed.'))
        self.stdout.write(json.dumps(counts))
