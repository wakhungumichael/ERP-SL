"""Local development worker when Celery/Beat are not running."""
import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections
from SL_Records.indexing import index_pending


class Command(BaseCommand):
    help = "Process queued file inspection and text extraction locally; production uses Celery/Beat."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--limit", type=int, default=5)
        parser.add_argument("--interval", type=int, default=5)

    def handle(self, *args, **options):
        if not (settings.RECORDS_CLAMD_HOST or settings.RECORDS_MALWARE_SCANNER):
            raise CommandError("Configure the private file scanner before starting this worker.")
        self.stdout.write("Local file inspection worker started.")
        try:
            while True:
                close_old_connections()
                try:
                    counts = index_pending(limit=max(1, min(25, options["limit"])))
                    if counts:
                        self.stdout.write(str(counts))
                except OperationalError:
                    if options["once"]:
                        raise
                    self.stderr.write("Database temporarily unavailable; retrying file inspection.")
                if options["once"]:
                    break
                time.sleep(max(1, options["interval"]))
        except KeyboardInterrupt:
            self.stdout.write("File inspection worker stopped.")
