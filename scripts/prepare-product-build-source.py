"""Commit a private release snapshot without changing the development Git index.

Usage: python scripts/prepare-product-build-source.py --output output/release-sources/NAME
Dependencies are linked locally and ignored; secrets, databases and uploads are
excluded by Git's ignore rules and a second explicit private-path check.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = {"backend", "artifacts", "lib", "deployment", "docs", "scripts"}
PRIVATE_DIRS = {".git", ".aws", ".codex", ".agents", "node_modules", "__pycache__", "media", "private_records", "private_config", "backups", "staticfiles"}
PRIVATE_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".pem", ".key", ".pfx", ".p12", ".license", ".log", ".zip"}


def git(*args, cwd=ROOT):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True, encoding="utf-8").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    parent = ROOT / "output/release-sources"
    if not output.is_relative_to(parent.resolve()) or output == parent.resolve():
        parser.error("Choose a new directory below output/release-sources.")
    if output.exists():
        parser.error("The snapshot already exists. Choose a new name; committed snapshots are immutable.")
    names = git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0")
    inventory = []
    for name in sorted(set(names)):
        relative = Path(name)
        if not name or relative.is_absolute() or ".." in relative.parts:
            continue
        if len(relative.parts) > 1 and relative.parts[0] not in SOURCE_DIRS:
            continue
        if any(part in PRIVATE_DIRS for part in relative.parts) or relative.suffix.lower() in PRIVATE_SUFFIXES or relative.name.lower().endswith((".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm", ".sqlite-journal", ".sqlite-wal", ".sqlite-shm", ".db-journal", ".db-wal", ".db-shm")):
            continue
        if relative.name.startswith(".env") and not relative.name.endswith(".example"):
            continue
        source = ROOT / relative
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise RuntimeError(f"Unsafe source path: {name}")
        if not source.is_file():  # Tracked files deleted in the working tree stay deleted.
            continue
        data = source.read_bytes()
        if b"-----BEGIN " + b"PRIVATE KEY-----" in data or b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----" in data:
            raise RuntimeError(f"Private key material found in source: {name}")
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        inventory.append({"path": relative.as_posix(), "sha256": hashlib.sha256(data).hexdigest()})
    (output / "SOURCE_SNAPSHOT.json").write_text(json.dumps({
        "origin_revision": git("rev-parse", "HEAD"), "files": inventory,
    }, indent=2) + "\n", encoding="utf-8")
    git("init", cwd=output)
    git("add", "--all", cwd=output)
    git("-c", "user.name=SL Product Builder", "-c", "user.email=product-builder@localhost",
        "commit", "-m", "Prepare maintained source for verified product releases", cwd=output)
    # Build tooling reuses installed dependencies. Application source is copied,
    # never linked, so the checkout cannot change when the developer edits it.
    for name in ["node_modules", "artifacts/erp-ui/node_modules", "lib/api-client-react/node_modules"]:
        original, link = ROOT / name, output / name
        if not original.exists():
            raise RuntimeError(f"Install build dependencies first: {name}")
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            subprocess.run(["powershell", "-NoProfile", "-Command",
                "New-Item -ItemType Junction -Path $env:SL_SNAPSHOT_LINK -Target $env:SL_SNAPSHOT_TARGET | Out-Null"],
                env={**os.environ, "SL_SNAPSHOT_LINK": str(link), "SL_SNAPSHOT_TARGET": str(original)},
                check=True, capture_output=True)
        else:
            link.symlink_to(original, target_is_directory=True)
    if git("status", "--porcelain", "--untracked-files=normal", cwd=output):
        raise RuntimeError("The prepared source checkout is not clean.")
    print(json.dumps({"source": str(output), "revision": git("rev-parse", "HEAD", cwd=output), "files": len(inventory), "clean": True}))


if __name__ == "__main__":
    main()
