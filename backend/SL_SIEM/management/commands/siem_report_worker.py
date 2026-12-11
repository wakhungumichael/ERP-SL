import signal
import time
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from SL_SIEM.report_schedules import report_worker_tick


class Command(BaseCommand):
    help = 'Generate due SIEM reports locally, one schedule at a time. No external delivery.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        stopping = False
        def stop(signum, frame):
            nonlocal stopping
            stopping = True
        handlers = {name: signal.signal(name, stop) for name in (signal.SIGINT, signal.SIGTERM)}
        self.stdout.write('SIEM report worker started; scheduled reports use stored ERP data.')
        try:
            while not stopping:
                close_old_connections()
                if report_worker_tick():
                    self.stdout.write('Processed one due report schedule.')
                if options['once']:
                    break
                for _ in range(30):
                    if stopping:
                        break
                    time.sleep(1)
        finally:
            for name, handler in handlers.items():
                signal.signal(name, handler)
