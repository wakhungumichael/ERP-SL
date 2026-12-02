"""Local scanner station helper. No web listener, full ERP credentials or remote shell.

Run with Python 3 + Pillow on the scanner workstation. Driver configuration is
operator-owned JSON; use scan for folder intake or serve for scoped ERP jobs.
"""
import argparse
from contextlib import contextmanager
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

MAX_INPUT = 200 * 1024 * 1024
MAX_OUTPUT = 20 * 1024 * 1024


def load_config(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("adapter") not in {"wia", "sane"}:
        raise ValueError("Choose adapter wia or sane in the station configuration.")
    for key, default, minimum, maximum in (("pages", 1, 1, 50), ("timeout_seconds", 180, 10, 900)):
        value = data.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise ValueError(f"{key} must be between {minimum} and {maximum}.")
        data[key] = value
    if not isinstance(data.get("device"), str) or not data["device"].strip():
        raise ValueError("Set device to an ID returned by list-devices.")
    if not isinstance(data.get("output_directory"), str) or not data["output_directory"]:
        raise ValueError("Set an existing private output_directory outside public media.")
    data["output_directory"] = str(Path(data["output_directory"]).resolve(strict=True))
    if not Path(data["output_directory"]).is_dir():
        raise ValueError("output_directory must be a directory.")
    options = data.get("sane_options", {})
    allowed = {"source", "mode", "resolution", "depth", "brightness", "contrast", "x", "y", "l", "t"}
    if not isinstance(options, dict) or any(k not in allowed or not isinstance(v, (str, int, float))
                                            or isinstance(v, bool) or len(str(v)) > 200 for k, v in options.items()):
        raise ValueError("Use supported sane_options from the device's capabilities output.")
    data["sane_options"] = options
    maximum = data.get("max_job_pages", 50)
    if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 50:
        raise ValueError("max_job_pages must be between 1 and 50.")
    if data.get("output_format", "pdf") not in {"pdf", "tiff"}:
        raise ValueError("output_format must be pdf or tiff.")
    for scope in ("wia_device_properties", "wia_item_properties"):
        props = data.get(scope, {})
        if not isinstance(props, dict) or any(not re.fullmatch(r"[0-9]{1,6}", k)
                or isinstance(v, bool) or not isinstance(v, int) for k, v in props.items()):
            raise ValueError(f"{scope} requires numeric property IDs and integer values.")
    if not isinstance(data.get("wia_show_settings", True), bool):
        raise ValueError("wia_show_settings must be true or false.")
    return data


def run_driver(argv, timeout):
    # argv is passed directly, never evaluated by a shell. Driver stderr stays
    # local; no document names/device addresses are sent to an external service.
    return subprocess.run(argv, check=True, timeout=timeout, capture_output=True)


def sane_command(config, staging):
    argv = ["scanimage", f"--device-name={config['device']}", "--format=tiff",
            f"--batch={staging / 'page-%04d.tiff'}", f"--batch-count={config['pages']}"]
    for key, value in config.get("sane_options", {}).items():
        argv.extend([f"-{key}", str(value)] if len(key) == 1 else [f"--{key}={value}"])
    return argv


def wia_command(action, config_path=None, staging=None):
    if platform.system() != "Windows":
        raise ValueError("The WIA adapter requires Windows. Use SANE on Linux.")
    executable = shutil.which("powershell.exe")
    if not executable:
        raise ValueError("Windows PowerShell is unavailable.")
    argv = [executable, "-NoProfile", "-STA", "-File",
            str(Path(__file__).with_name("records_scan_wia.ps1")), "-Action", action]
    if config_path:
        argv.extend(["-ConfigPath", str(config_path)])
    if staging:
        argv.extend(["-StagingDirectory", str(staging)])
    return argv


def publish_job(staging, output, expected_pages, output_format="pdf"):
    from PIL import Image, ImageSequence
    files = sorted(staging.glob("page-*.tiff"))
    if not files or any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("No complete scan was returned.")
    if sum(p.stat().st_size for p in files) > MAX_INPUT:
        raise ValueError("Scan exceeds the 200 MiB input limit. Reduce resolution or page count.")
    frames = []
    pixels = 0
    pdf_resolution = 300.0
    try:
        for path in files:
            with Image.open(path) as image:
                for frame in ImageSequence.Iterator(image):
                    if not frames:
                        dpi = frame.info.get("dpi", (300, 300))
                        if isinstance(dpi, (tuple, list)) and dpi and 50 <= float(dpi[0]) <= 1200:
                            pdf_resolution = float(dpi[0])
                    pixels += frame.width * frame.height
                    if pixels > 50_000_000:
                        raise ValueError("Scan exceeds the 50 million pixel job limit. Split the job.")
                    if len(frames) >= expected_pages:
                        raise ValueError("Driver returned more pages than requested; review device settings.")
                    frames.append(frame.convert("RGB"))
        if len(frames) != expected_pages:
            raise ValueError("Incomplete scan; no document published. Check feeder and page count.")
        if output_format not in {"pdf", "tiff"}:
            raise ValueError("Unsupported output format.")
        result = staging / f"completed.{output_format}"
        options = {"compression": "tiff_deflate"} if output_format == "tiff" else {"resolution": pdf_resolution}
        frames[0].save(result, format=output_format.upper(), save_all=True, append_images=frames[1:], **options)
        if result.stat().st_size > MAX_OUTPUT:
            raise ValueError("Scan exceeds the 20 MiB capture limit. Reduce resolution or split the job.")
        target = output / f"scan-{uuid.uuid4().hex}.{output_format}"
        # Same-filesystem rename publishes only a completed job. Staging is a
        # child of output and is ignored by the non-recursive server importer.
        os.replace(result, target)
        return target
    finally:
        for frame in frames:
            frame.close()


def scan(config):
    output = Path(config["output_directory"])
    with tempfile.TemporaryDirectory(prefix=".edrms-scan-", dir=output) as directory:
        staging = Path(directory)
        if config["adapter"] == "sane":
            run_driver(sane_command(config, staging), config["timeout_seconds"])
        else:
            config_path = staging / "station.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            run_driver(wia_command("scan", config_path, staging), config["timeout_seconds"])
        return publish_job(staging, output, config["pages"], config.get("output_format", "pdf"))


@contextmanager
def station_lock(root):
    with (root / ".edrms-agent.lock").open("a+b") as lock:
        if not lock.tell():
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Another agent is already using this output folder.")
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def serve(config):
    """Outbound-only queue. Completed output survives upload/network failures."""
    import requests
    from urllib.parse import urlparse
    endpoint = str(config.get("server_url", "")).rstrip("/")
    parsed = urlparse(endpoint)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("Use an HTTPS server_url (HTTP is allowed only on localhost).")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use a server URL without credentials or query parameters.")
    key = config.get("station_key")
    if not isinstance(key, str) or not key:
        raise ValueError("Set the station_key issued by EDRMS in this private configuration.")
    endpoint += "/api/records/scanner-agent/"
    root = Path(config["output_directory"]).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Use a private output directory.")
    with station_lock(root):
        poll_jobs({**config, "output_directory": str(root)}, endpoint, key, root)


def poll_jobs(config, endpoint, key, root):
    import requests
    headers = {"Authorization": "Scanner " + key}
    pending = root / ".edrms-pending-job.json"
    print("Scanner station running. Keep this private folder and configuration protected. Ctrl+C stops polling.")
    while True:
        try:
            if pending.exists():
                job = json.loads(pending.read_text())
                source = Path(job["file"]) if job.get("file") else None
                if source and source.is_symlink():
                    raise ValueError("Pending output cannot be a symbolic link.")
                output = source.resolve() if source else None
                if output and output.parent != root:
                    raise ValueError("Pending output is outside the station folder.")
                if output:
                    with output.open("rb") as stream:
                        response = requests.post(endpoint, headers=headers, data={"job": job["id"]}, files={"file": (output.name, stream)}, timeout=90, allow_redirects=False)
                else:
                    response = requests.post(endpoint, headers=headers, json={"job": job["id"], "failed": True}, timeout=30, allow_redirects=False)
                response.raise_for_status()
                status = response.json().get("status")
                pending.unlink()  # Original completed file remains for local recovery/retention policy.
                print("Job captured by EDRMS." if status == "completed" else "Job closed without capture. Any local output is retained.")
            else:
                response = requests.post(endpoint, headers=headers, json={}, timeout=30, allow_redirects=False)
                response.raise_for_status()
                job = response.json().get("job")
                if job:
                    result = {"id": job["id"], "file": None}
                    # Persist before touching the feeder; a crash cannot silently rescan it.
                    pending.write_text(json.dumps(result))
                    try:
                        pages = job["pages"]
                        if isinstance(pages, bool) or not isinstance(pages, int) or not 1 <= pages <= config.get("max_job_pages", 50):
                            raise ValueError("Job page count exceeds the station limit.")
                        result["file"] = str(scan({**config, "pages": pages}))
                        temporary = pending.with_suffix(".tmp")
                        temporary.write_text(json.dumps(result))
                        os.replace(temporary, pending)
                    except (ValueError, OSError, subprocess.SubprocessError) as exc:
                        print(f"Local scan failed ({type(exc).__name__}). Check the device and its configuration.")
                    continue
        except requests.RequestException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            print(f"EDRMS connection/result unavailable (HTTP {status or 'network'}). Pending output is retained; retrying.")
        time.sleep(5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list-devices", "capabilities", "scan", "serve"])
    parser.add_argument("--adapter", choices=["wia", "sane"], default="wia" if platform.system() == "Windows" else "sane")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "list-devices":
            argv = wia_command("list-devices") if args.adapter == "wia" else ["scanimage", "-L"]
            result = run_driver(argv, 30)
            print(result.stdout.decode(errors="replace"))
        else:
            if not args.config:
                parser.error("--config is required for capabilities or scan")
            config = load_config(args.config)
            if args.action == "serve":
                serve(config)
            elif args.action == "scan":
                print(f"Completed scan: {scan(config)}")
            else:
                argv = wia_command("capabilities", args.config.resolve()) if config["adapter"] == "wia" else [
                    "scanimage", f"--device-name={config['device']}", "--help"]
                result = run_driver(argv, 30)
                print(result.stdout.decode(errors="replace"))
                print(result.stderr.decode(errors="replace"))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        # Failed/aborted driver jobs never publish partial files for import.
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(exc.stderr.decode(errors="replace")[:4000])
        parser.exit(1, f"Scan station failed ({type(exc).__name__}): {exc}\nNo partial job was published.\n")


if __name__ == "__main__":
    main()
