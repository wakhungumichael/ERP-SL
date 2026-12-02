"""Run on the private maintained-source build host, never inside a client export."""
import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from Platform_Core.models import ProductEntitlement, ProductRelease
from Platform_Core.product_releases import process_release, renew_entitlement


class Command(BaseCommand):
    help = "Process queued verified builds and explicitly authorized automatic annual renewals."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--renew-only", action="store_true")

    def handle(self, *args, **options):
        if not settings.SL_PRODUCT_AUTHORITY_ENABLED:
            raise CommandError("This command belongs on the SaaS authority.")
        if not options["renew_only"] and not settings.SL_PRODUCT_BUILDER_ENABLED:
            raise CommandError("Set SL_PRODUCT_BUILDER_ENABLED=true on the private build host.")
        while True:
            if not options["renew_only"]:
                for pk in ProductRelease.objects.filter(status="queued").order_by("created_at").values_list("pk", flat=True)[:10]:
                    result = process_release(pk)
                    self.stdout.write(f"Release {result.uid}: {result.status}")
            due = ProductEntitlement.objects.filter(renewal_mode="automatic", license__status__in=["active", "expired"],
                license__expiry_date__lte=timezone.now(), license__tenant__is_active=True, license__tenant__status="active")
            for pk in due.values_list("pk", flat=True):
                try:
                    renew_entitlement(pk, automatic=True)
                except ValidationError:
                    self.stderr.write(f"Licence {pk}: renewal requires operator attention.")
            if options["once"]:
                return
            time.sleep(10)
