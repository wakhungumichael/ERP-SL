from collections import Counter
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from Platform_Core.models import Tenant
from SL_Records.inspection import inspect_version
from SL_Records.models import DocumentVersion
from SL_Records.search import update_search


class Command(BaseCommand):
    help = "Inspect existing private files for one organization without changing document bytes."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--limit", type=int, default=25)
        parser.add_argument("--all", action="store_true", help="Recheck previously inspected versions too.")

    def handle(self, *args, **options):
        if not (settings.RECORDS_CLAMD_HOST or settings.RECORDS_MALWARE_SCANNER):
            raise CommandError("Configure the private scanner first.")
        try:
            tenant = Tenant.objects.get(code=options["tenant"])
        except Tenant.DoesNotExist:
            raise CommandError("Organization not found.")
        versions = DocumentVersion.objects.filter(document__tenant=tenant).exclude(document__record_status="disposed")
        if not options["all"]:
            versions = versions.filter(Q(inspection__malware__isnull=True) | Q(inspection__malware__in=["not_configured", "failed"]) | Q(inspection={}))
        counts = Counter()
        for version in versions.order_by("pk")[:max(1, min(100, options["limit"]))]:
            report = inspect_version(version)
            counts[report["malware"] if report["integrity"] == "verified" else "integrity_failed"] += 1
            update_search(version.document)
        self.stdout.write(str(dict(counts)))
