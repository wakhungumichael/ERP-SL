from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_SIEM.models import Endpoint
from SL_SIEM.sca import sync_sca
from SL_SIEM.ingestion import ImportUnavailable


class Command(BaseCommand):
    help = 'Read one bounded endpoint SCA snapshot with the saved dedicated reader.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--agent-id')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(code=options['tenant_code'], is_active=True, status='active').first()
        if not tenant:
            raise CommandError('Choose an active organization.')
        endpoint = Endpoint.objects.filter(tenant=tenant, agent_id=options['agent_id'], provider='wazuh',
            is_synthetic=False, inventory_present=True).first() if options['agent_id'] else None
        if options['agent_id'] and not endpoint:
            raise CommandError('Choose an observed Wazuh endpoint in this organization.')
        try:
            result = sync_sca(tenant, endpoint=endpoint)
        except ImportUnavailable as error:
            raise CommandError(str(error)) from None
        self.stdout.write('SCA collection: '+str(result['counts']))
