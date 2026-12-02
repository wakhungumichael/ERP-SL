import json
from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_Records.capture import capture_health


class Command(BaseCommand):
    help = "Report OCR executables, installed languages and configured scanner-folder aliases on this host."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(code=options["tenant"])
        except Tenant.DoesNotExist:
            raise CommandError("Organization not found.")
        self.stdout.write(json.dumps(capture_health(tenant), indent=2))
