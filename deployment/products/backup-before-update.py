"""Cold PostgreSQL/document backup before a product update; leaves apps stopped.

Run from the current installation. The database and Redis remain running.
The backup directory contains private credentials and must be kept protected.
"""
import argparse
import csv
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current", required=True)
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--retained-images", help="Operator JSON binding retained image tags to the current containers and exact platform manifests.")
    args = parser.parse_args()
    current, output = Path(args.current).resolve(), Path(args.output).absolute()
    if output.exists() or output.is_relative_to(current) or output.resolve().is_relative_to(current):
        raise ValueError("Choose a NEW private backup directory outside the installation.")
    if not (current / ".env").is_file() or not (current / "PRODUCT.json").is_file():
        raise ValueError("Current installation or its private configuration is missing.")
    command = ["docker", "compose", "--project-name", args.project_name, "--env-file", str(current / ".env"),
        "-f", str(current / "deployment/products/compose.yml")]

    def run(*arguments, capture=False, current_images=False):
        override = ["-f", str(output / "rollback-images.json")] if current_images else []
        return subprocess.run([*command, *override, *arguments], check=True, text=True, capture_output=capture)

    containers = {service: run("ps", "-aq", service, capture=True).stdout.strip()
        for service in ["db", "backend", "frontend", "worker", "beat"]}
    if any(not value or len(value.splitlines()) != 1 for value in containers.values()):
        raise ValueError("Existing service containers were not found. Check the Compose project name.")
    retained = json.loads(Path(args.retained_images).read_text()) if args.retained_images else None
    verified_images = {}
    for service in ["backend", "frontend", "worker", "beat"]:
        runtime = json.loads(subprocess.check_output(["docker", "inspect", containers[service]], text=True))[0]
        if retained is None:
            verified_images[service] = runtime["Image"]
            continue
        reference = retained[service]
        image = reference["image"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9._/:@-]+", image) or reference["container_id"] != runtime["Id"]:
            raise ValueError("Retained image does not belong to the current runtime container.")
        descriptor = runtime.get("ImageManifestDescriptor") or {}
        platform = descriptor.get("platform") or {}
        if not platform.get("os") or not platform.get("architecture") or not descriptor.get("digest"):
            raise ValueError("Runtime platform identity is unavailable; no retained image was accepted.")
        platform_name = platform["os"] + "/" + platform["architecture"]
        if platform.get("variant"):
            platform_name += "/" + platform["variant"]
        inspected = json.loads(subprocess.check_output(["docker", "image", "inspect", "--platform", platform_name, image], text=True))[0]
        if reference["manifest_digest"] != descriptor["digest"] or (inspected.get("Descriptor") or {}).get("digest") != descriptor["digest"]:
            raise ValueError("Retained image differs from the current runtime platform manifest.")
        verified_images[service] = image
    output.mkdir(parents=True, mode=0o700)
    if os.name == "nt":
        identity = next(csv.reader([subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], text=True).strip()]))[1]
        subprocess.run(["icacls", str(output), "/inheritance:r", "/grant:r", f"*{identity}:(OI)(CI)F"], check=True, capture_output=True)
    shutil.copyfile(current / ".env", output / ".env")
    if os.name != "nt":
        (output / ".env").chmod(0o600)
    shutil.copyfile(current / "PRODUCT.json", output / "PRODUCT.json")
    images = {}
    label = uuid.uuid4().hex[:12]
    for service in ["backend", "frontend", "worker", "beat"]:
        image = verified_images[service]
        tag = f"sl-product-rollback-{service}:{label}"
        subprocess.run(["docker", "image", "tag", image, tag], check=True)
        images[service] = tag
    (output / "rollback-images.json").write_text(json.dumps({"services": {service: {"image": image} for service, image in images.items()}}, indent=2), encoding="utf-8")
    # Keeping all application writers stopped makes the database/document pair consistent.
    run("stop", "frontend", "worker", "beat", "backend")
    try:
        dump_path = f"/tmp/sl-product-backup-{label}.dump"
        run("exec", "-T", "db", "sh", "-c",
            'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$1"', "backup", dump_path)
        run("cp", f"db:{dump_path}", str(output / "database.dump"))
        run("exec", "-T", "db", "rm", dump_path)
        code = ("import tarfile; from pathlib import Path; "
            "paths=['private_records','media','private_config']; "
            "archive=tarfile.open('/backup/private-storage.tar.gz','w:gz'); "
            "[(archive.add('/app/backend/'+name,arcname=name)) for name in paths if Path('/app/backend/'+name).exists()]; archive.close()")
        # Preparation may have replaced the usual tags with the next release.
        # Archive with the actual current runtime image captured before stopping.
        run("run", "--rm", "--no-deps", "-v", str(output) + ":/backup", "--entrypoint", "python", "backend", "-c", code, current_images=True)
        if not (output / "database.dump").stat().st_size or not (output / "private-storage.tar.gz").stat().st_size:
            raise ValueError("Backup files are empty.")
        (output / "BACKUP_COMPLETE.json").write_text(json.dumps({"project": args.project_name,
            "source_directory": str(current), "database": "database.dump", "storage": "private-storage.tar.gz",
            "rollback_images": images, "apps_stopped": True}, indent=2), encoding="utf-8")
    except Exception:
        print("BACKUP FAILED. No new migrations have been run. Apps remain stopped; inspect the failure before continuing.")
        raise
    print("Backup complete: " + str(output))
    print("APPLICATIONS ARE STOPPED. Continue the documented migration/start procedure, or use the current Compose file to start the unchanged application again.")


if __name__ == "__main__":
    main()
