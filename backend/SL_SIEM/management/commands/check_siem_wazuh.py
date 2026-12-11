import requests
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from datetime import timedelta

from Platform_Core.models import Tenant
from Platform_Core.audit import log_business_event
from SL_SIEM.providers import configured_provider


class Command(BaseCommand):
    help = "Explicitly test an administrator-approved dedicated Wazuh connection using read-only inventory/search operations."

    def add_arguments(self, parser):
        parser.add_argument("--tenant-code", required=True)

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(code=options["tenant_code"], is_active=True, status="active").first()
        if not tenant:
            raise CommandError("Active organization not found.")
        try:
            with configured_provider(tenant) as provider:
                agents = provider.agents(limit=1)
                now = timezone.now()
                alerts = provider.search_alerts(start=now - timedelta(minutes=15), end=now, limit=1)
            if not isinstance(agents.get("data", {}).get("affected_items"), list) or agents.get("error", 0) != 0:
                raise ValueError("Unexpected manager response")
            if not isinstance(alerts.get("hits", {}).get("hits"), list):
                raise ValueError("Unexpected indexer response")
        except (ImproperlyConfigured, requests.RequestException, ValueError, AttributeError, KeyError):
            log_business_event(event_group="siem", event_type="siem.wazuh.connection_test", tenant=tenant, status="failed",
                note="Connection test failed; verify backend configuration, network, TLS and read-only service permissions.")
            # Do not print request objects, URLs, response bodies or credentials.
            raise CommandError("Connection unavailable or disabled. Check approved backend configuration, TLS and read-only service permissions.") from None
        log_business_event(event_group="siem", event_type="siem.wazuh.connection_test", tenant=tenant,
            note="Read-only manager inventory and indexer search succeeded. No synchronization or response action was performed.")
        self.stdout.write(self.style.SUCCESS("Wazuh Manager and Indexer read-only requests succeeded. Live data was not imported."))
