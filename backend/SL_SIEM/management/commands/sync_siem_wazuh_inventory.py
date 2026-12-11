import json
from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_SIEM.inventory import sync_inventory
from SL_SIEM.ingestion import ImportUnavailable


class Command(BaseCommand):
    help = 'Read Wazuh agent inventory and group memberships into this organization; no Wazuh settings are changed.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        if not options['apply']:
            self.stdout.write('Preview: read Manager agents and group memberships. Use --apply to store the inventory. No requests were made.')
            return
        tenant = Tenant.objects.filter(code=options['tenant_code'], is_active=True, status='active').first()
        if not tenant:
            raise CommandError('Active organization not found.')
        try:
            result = sync_inventory(tenant)
        except ImportUnavailable as error:
            raise CommandError(str(error)) from None
        self.stdout.write('Wazuh inventory synchronized: ' + json.dumps(result['counts']))
