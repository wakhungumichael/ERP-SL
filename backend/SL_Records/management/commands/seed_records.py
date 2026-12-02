from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from Platform_Core.models import Tenant
from SL_Records.models import DataClass, Descriptor, MetadataField, NumberingSequence


class Command(BaseCommand):
    help = "Create starter metadata templates for one organization without changing subscriptions or existing configuration."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(code=options["tenant"])
        except Tenant.DoesNotExist:
            raise CommandError("Organization not found.")
        base, _ = DataClass.objects.get_or_create(tenant=tenant, code="general", defaults={"name": "General documents"})
        for code, name in [("contracts", "Contracts"), ("hr", "HR documents"), ("projects", "Project documents"), ("correspondence", "Correspondence")]:
            DataClass.objects.get_or_create(tenant=tenant, code=code, defaults={"name": name, "parent": base})
        for code, name, kind, category, required in [
            ("external_reference", "External reference", "text", base, False),
            ("contract_number", "Contract number", "text", DataClass.objects.get(tenant=tenant, code="contracts"), True),
            ("supplier", "Supplier", "text", DataClass.objects.get(tenant=tenant, code="contracts"), True),
            ("contract_value", "Contract value", "currency", DataClass.objects.get(tenant=tenant, code="contracts"), False),
            ("expiry_date", "Expiry date", "date", DataClass.objects.get(tenant=tenant, code="contracts"), False),
        ]:
            descriptor, _ = Descriptor.objects.get_or_create(tenant=tenant, code=code, defaults={"name": name, "field_type": kind, "is_global": True})
            MetadataField.objects.get_or_create(tenant=tenant, data_class=category, descriptor=descriptor, defaults={"required": required})
        for direction, prefix in [("", "DOC"), ("incoming", "IN"), ("outgoing", "OUT"), ("internal", "INT")]:
            NumberingSequence.objects.get_or_create(tenant=tenant, name=f"{direction or 'General'} documents", defaults={"prefix": prefix, "direction": direction})
        self.stdout.write(self.style.SUCCESS("Starter metadata templates and numbering rules are ready."))
