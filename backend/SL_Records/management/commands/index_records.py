from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_Records.indexing import index_pending


class Command(BaseCommand):
    help = "Extract repository text and OCR pending files; requires local Tesseract/Poppler for scans."

    def add_arguments(self, parser):
        parser.add_argument("--tenant")
        parser.add_argument("--limit", type=int, default=25)
        parser.add_argument("--retry", action="store_true")

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(code=options["tenant"]) if options["tenant"] else None
        except Tenant.DoesNotExist:
            raise CommandError("Organization not found.")
        self.stdout.write(str(index_pending(tenant=tenant, limit=max(1, min(100, options["limit"])), retry=options["retry"])))
