import hashlib
import json
import zipfile

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Verify a records preservation package without extracting private files."

    def add_arguments(self, parser):
        parser.add_argument("package")

    def handle(self, *args, **options):
        try:
            with zipfile.ZipFile(options["package"]) as archive:
                info = archive.getinfo("manifest.json")
                if info.file_size > 8 * 1024 * 1024:
                    raise ValueError("Manifest too large")
                manifest = json.loads(archive.read(info))
                if manifest.get("format") != "sl-erp-record-package-v1":
                    raise ValueError("Unsupported package format")
                for version in manifest["versions"]:
                    info = archive.getinfo(version["path"])
                    if info.file_size != version["size_bytes"] or info.file_size > 20 * 1024 * 1024:
                        raise ValueError("File size mismatch")
                    digest = hashlib.sha256()
                    with archive.open(info) as file:
                        while chunk := file.read(1024 * 1024):
                            digest.update(chunk)
                    if digest.hexdigest() != version["sha256"]:
                        raise ValueError("File checksum mismatch")
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            raise CommandError(f"Package verification failed: {exc}")
        self.stdout.write(f"Verified {len(manifest['versions'])} file versions. This confirms package integrity, not certification or storage immutability.")
