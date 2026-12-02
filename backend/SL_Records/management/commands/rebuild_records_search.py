from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_Records.models import Document
from SL_Records.search import update_search


class Command(BaseCommand):
    help = "Rebuild current document metadata/text search indexes, optionally for one organization."

    def add_arguments(self, parser):
        parser.add_argument("--tenant")

    def handle(self, *args, **options):
        qs = Document.objects.all()
        if options["tenant"]:
            if not Tenant.objects.filter(code=options["tenant"]).exists():
                raise CommandError("Organization not found.")
            qs = qs.filter(tenant__code=options["tenant"])
        count = 0
        for document in qs.iterator(chunk_size=100):
            update_search(document)
            count += 1
        self.stdout.write(f"Indexed {count} documents.")
