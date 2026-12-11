from django.core.management.base import BaseCommand, CommandError
from Platform_Core.models import Tenant
from SL_SIEM.analysis import backfill_analysis


class Command(BaseCommand):
    help = 'Project existing local SIEM evidence for FIM, SCA and MITRE views. Makes no Wazuh requests.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-code', required=True)
        parser.add_argument('--batch-size', type=int, default=500)
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(code=options['tenant_code'], is_active=True).first()
        if not tenant or not 1 <= options['batch_size'] <= 1000:
            raise CommandError('Choose an active organization and a batch size of 1–1000.')
        if not options['apply']:
            self.stdout.write('Preview only. Add --apply to project retained local evidence; no Wazuh requests are made.')
            return
        total = 0
        while True:
            count = backfill_analysis(tenant, batch_size=options['batch_size'])
            total += count
            if not count:
                break
            self.stdout.write(f'Projected {total} local observations.')
        self.stdout.write(self.style.SUCCESS(f'Completed: {total} local observations.'))
