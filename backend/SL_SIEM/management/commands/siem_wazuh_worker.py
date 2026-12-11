import time
import uuid
import signal

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from Platform_Core.models import Tenant
from SL_SIEM.continuous import configure_schedule, release_worker, worker_tick
from SL_SIEM.ingestion import ImportUnavailable


class Command(BaseCommand):
    help = 'Run serialized automatic Wazuh ingestion. Alerts every 15s; inventory every 5 minutes; failure backoff.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code')
        switches = parser.add_mutually_exclusive_group()
        switches.add_argument('--enable', action='store_true', help='Persistently enable this tenant schedule, then run.')
        switches.add_argument('--disable', action='store_true', help='Pause this tenant schedule and exit.')
        parser.add_argument('--once', action='store_true', help='Process currently due schedules once and exit.')

    def handle(self, *args, **options):
        if options['enable'] or options['disable']:
            tenant = Tenant.objects.filter(code=options['tenant_code'], is_active=True, status='active').first()
            if not tenant:
                raise CommandError('Provide --tenant-code for an active organization.')
            try:
                configure_schedule(tenant, enabled=options['enable'])
            except ImportUnavailable as error:
                raise CommandError(str(error)) from None
            if options['disable']:
                self.stdout.write('Automatic ingestion paused.')
                return
        token = uuid.uuid4()
        stopping = False
        def stop_after_batch(signum, frame):
            nonlocal stopping
            stopping = True
        handlers = {name: signal.signal(name, stop_after_batch) for name in (signal.SIGINT, signal.SIGTERM)}
        self.stdout.write('Wazuh worker started: one request at a time; 15s alert polling, 300s inventory, persistent checkpoints and backoff.')
        try:
            while not stopping:
                close_old_connections()
                processed = worker_tick(token)
                if processed:
                    self.stdout.write(f'Processed {processed} due schedule(s).')
                if options['once']:
                    break
                time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write('Wazuh worker stopped.')
        finally:
            release_worker(token)
            for name, handler in handlers.items():
                signal.signal(name, handler)
