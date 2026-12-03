"""Private bridge for the host installer. It is never called by a web request."""
import json
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from Platform_Core.product_installation import heartbeat, claim_installation, installation_progress


class Command(BaseCommand):
    help = 'Exchange approved update jobs with the separately installed local host agent.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['heartbeat', 'claim', 'progress', 'ready'])
        parser.add_argument('--agent-id', required=True)
        parser.add_argument('--job-id')
        parser.add_argument('--phase')

    def handle(self, *args, **options):
        try:
            action = options['action']
            if action == 'heartbeat':
                heartbeat(options['agent_id']); result = {'ok': True}
            elif action == 'claim':
                result = claim_installation(options['agent_id'])
            elif action == 'ready':
                from django.apps import apps
                from SL_ERP.celery_app import app
                inspector = app.control.inspect(timeout=2)
                active, reserved = inspector.active(), inspector.reserved()
                editors = apps.get_model('SL_Records', 'CollaborativeOfficeSession').objects.filter(status='active').exists() if apps.is_installed('SL_Records') else False
                if apps.is_installed('SL_Records'):
                    editors = editors or apps.get_model('SL_Records', 'OfficeEditSession').objects.exclude(status='closed').exists()
                result = {'ready': not editors
                          and active is not None and reserved is not None and not any(active.values()) and not any(reserved.values())}
            else:
                result = installation_progress(options['job_id'], options['agent_id'], options['phase'])
            self.stdout.write(json.dumps(result))
        except (ValidationError, ValueError) as error:
            raise CommandError('; '.join(error.messages) if isinstance(error, ValidationError) else 'Invalid installer request.') from None
