import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from Platform_Core.product_licensing import verify_certificate


class Command(BaseCommand):
    help = "Verify and install a signed licence, or refresh it from the configured HTTPS SaaS authority."

    def add_arguments(self, parser):
        parser.add_argument("--certificate", help="Operator-provided plain text signed certificate file for offline import.")

    def handle(self, *args, **options):
        destination = Path(settings.SL_LICENSE_CERTIFICATE_FILE)
        try:
            if options["certificate"]:
                source = Path(options["certificate"])
                if source.stat().st_size > 20000:
                    raise CommandError("Certificate is too large.")
                token = source.read_text(encoding="utf-8").strip()
            else:
                origin = urlsplit(settings.SL_LICENSE_AUTHORITY_URL)
                if origin.scheme != "https" or not origin.hostname or origin.username or origin.password or origin.path not in {"", "/"} or origin.query or origin.fragment:
                    raise CommandError("Configure SL_LICENSE_AUTHORITY_URL as a trusted HTTPS origin.")
                if not settings.SL_LICENSE_KEY:
                    raise CommandError("Configure this deployment's SL_LICENSE_KEY.")
                with requests.post(settings.SL_LICENSE_AUTHORITY_URL.rstrip("/") + "/api/platform/product-license/check/",
                    headers={"Authorization": "ProductLicense " + settings.SL_LICENSE_KEY},
                    json={"deployment_id": settings.SL_DEPLOYMENT_ID}, timeout=(5, 20), allow_redirects=False, stream=True) as response:
                    if response.status_code == 403:
                        # A definite revocation/expiry response invalidates the cached lease.
                        if destination.exists():
                            destination.write_text("", encoding="utf-8")
                        raise CommandError("The authority refused this licence. Contact the SaaS administrator.")
                    if response.status_code != 200:
                        raise CommandError("Licence refresh unavailable; the existing signed lease keeps its original expiry.")
                    data = response.raw.read(20001, decode_content=True)
                    if len(data) > 20000:
                        raise CommandError("Licence response exceeds the allowed size.")
                    import json
                    token = json.loads(data)["certificate"]
            verify_certificate(token)
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".license-", dir=destination.parent)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(token + "\n")
                os.replace(temporary, destination)
            finally:
                if Path(temporary).exists():
                    Path(temporary).unlink()
            self.stdout.write("Product licence verified and installed.")
        except (OSError, requests.RequestException, ValidationError, ValueError, KeyError) as exc:
            # No remote bodies, tokens, or HTTP authorization headers in command output.
            raise CommandError("Licence could not be verified or refreshed. Check deployment identity, trusted public key and authority connectivity.") from None
