from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from rest_framework.exceptions import APIException
from SL_Records.capture import import_scan_folder
from SL_Records.models import CaptureProfile


class Command(BaseCommand):
    help = "Import stable PDF/images from an operator-approved scanner inbox. Dry run unless --apply; never deletes originals."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--profile", required=True, help="Capture profile code")
        parser.add_argument("--user", required=True, help="Active intake user with this organization selected")
        parser.add_argument("--limit", type=int, default=25)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(username=options["user"], is_active=True)
            profile = CaptureProfile.objects.select_related("tenant").get(tenant__code=options["tenant"], code=options["profile"])
            counts = import_scan_folder(profile, actor, apply=options["apply"], limit=options["limit"])
        except (CaptureProfile.DoesNotExist, get_user_model().DoesNotExist, OSError, APIException):
            raise CommandError("Intake unavailable. Check the active organization, module, user permissions, profile and private folder configuration.")
        self.stdout.write(("APPLY " if options["apply"] else "DRY RUN ") + str(counts))
