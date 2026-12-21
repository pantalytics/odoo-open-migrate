"""Spike: a backup over 100 MB through the real screen, a real browser and a real S3 server.

    .venv/bin/python docs/spikes/bucket_upload_minio.py --minio PATH/TO/minio [--size-mib 120]

What it does, and what the README beside it reports:

1. MinIO on a free loopback port, a temp data folder, made-up credentials; the
   bucket made, the library's `Bucket.ensure_rules([origin], 2, 2)` tried, and
   the lifecycle rule read back.
2. `python -m odoo_open_migrate serve --fake` on a free loopback port with
   `OOM_UPLOAD_S3_*` pointing at MinIO; its start-up line must name the bucket.
3. A backup zip shaped like Odoo's (manifest.json, dump.sql, filestore/ of
   random bytes, stored), over 100 MB, and its SHA-256.
4. Chromium (Playwright) opens the screen, puts the zip on the drop zone's file
   input and waits until the job is `uploaded`.
5. Checks: the job folder's backup.zip has the same SHA-256; the browser sent
   more than one part PUT to MinIO; the bucket holds no object and no unfinished
   multipart upload; the browser logged no console error.

Exits 0 only when every claim holds. Demo data only; nothing leaves loopback.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from odoo_open_file_upload import Bucket, BucketError
from playwright.sync_api import sync_playwright

ACCESS = "spikeadmin"  # made up, loopback only
SECRET = "spike-secret-local-only"
BUCKET = "spike-uploads"
REGION = "us-east-1"
MIB = 1024 * 1024
SERVE = [sys.executable, "-m", "odoo_open_migrate", "serve", "--fake", "--no-ai"]
MANIFEST = {
    "odoo_dump": "1",
    "db_name": "demo",
    "version": "16.0",
    "version_info": [16, 0, 0, "final", 0, ""],
    "major_version": "16.0",
    "pg_version": "14.0",
    "modules": {"base": "16.0.1.3", "web": "16.0.1.0", "mail": "16.0.1.10", "sale": "16.0.1.2"},
}

results: list[tuple[str, bool, str]] = []


def claim(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{': ' + detail if detail else ''}", flush=True)
    return ok


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except urllib.error.HTTPError:
            return True  # it answers
        except OSError:
            time.sleep(0.2)
    return False


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * MIB), b""):
            h.update(chunk)
    return h.hexdigest()


def make_backup(path: Path, size_mib: int) -> None:
    """manifest.json, dump.sql and a filestore of random (incompressible) files, stored."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST))
        zf.writestr("dump.sql", "-- demo database for the spike\nSELECT 1;\n")
        left, n = size_mib * MIB, 0
        while left > 0:
            chunk = min(left, 4 * MIB)
            name = f"filestore/{n % 256:02x}/{secrets.token_hex(20)}"
            zf.writestr(name, os.urandom(chunk))
            left -= chunk
            n += 1


def lifecycle_xml(expire_days: int, abort_days: int) -> ET.Element:
    """The same rule `ensure_rules` writes, for a server that refuses the CORS half."""
    life = ET.Element("LifecycleConfiguration")
    rule = ET.SubElement(life, "Rule")
    ET.SubElement(rule, "ID").text = "odoo-open-file-upload"
    ET.SubElement(ET.SubElement(rule, "Filter"), "Prefix").text = ""
    ET.SubElement(rule, "Status").text = "Enabled"
    ET.SubElement(ET.SubElement(rule, "Expiration"), "Days").text = str(expire_days)
    abort = ET.SubElement(rule, "AbortIncompleteMultipartUpload")
    ET.SubElement(abort, "DaysAfterInitiation").text = str(abort_days)
    return life


def open_multipart_uploads(bucket: Bucket) -> int:
    body, _ = bucket._call("GET", query={"uploads": ""})
    return sum(1 for el in ET.fromstring(body).iter() if el.tag.endswith("}Upload"))


def stop(proc: subprocess.Popen | None) -> None:
    if proc and proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def run(args: argparse.Namespace, work: Path) -> None:
    repo = Path(__file__).resolve().parents[2]
    s3_port, web_port = free_port(), free_port()
    endpoint = f"http://127.0.0.1:{s3_port}"
    origin = f"http://127.0.0.1:{web_port}"
    minio = serve = None
    try:
        # 1. MinIO. It does not implement PutBucketCors; its CORS is the
        # MINIO_API_CORS_ALLOW_ORIGIN setting, so the origin goes there too.
        env = os.environ | {
            "MINIO_ROOT_USER": ACCESS,
            "MINIO_ROOT_PASSWORD": SECRET,
            "MINIO_API_CORS_ALLOW_ORIGIN": origin,
            "MINIO_BROWSER": "off",
        }
        minio_log = (work / "minio.log").open("w")
        minio = subprocess.Popen(
            [args.minio, "server", str(work / "s3"), "--address", f"127.0.0.1:{s3_port}"],
            env=env,
            stdout=minio_log,
            stderr=subprocess.STDOUT,
        )
        if not claim("MinIO answers", wait_http(f"{endpoint}/minio/health/live", 30), endpoint):
            return
        bucket = Bucket(endpoint, REGION, BUCKET, ACCESS, SECRET, path_style=True)
        bucket._call("PUT")  # make the bucket
        try:
            bucket.ensure_rules([origin], expire_days=2, abort_days=2)
            print("ensure_rules: CORS and lifecycle stored", flush=True)
        except BucketError as exc:
            print(f"ensure_rules refused: {exc.reason} {exc.detail}", flush=True)
            bucket._put_config("lifecycle", lifecycle_xml(2, 2))
        stored = bucket.get_config("lifecycle").decode()
        claim("lifecycle rule stored (expire after 2 days)", "<Days>2</Days>" in stored)
        # Not a claim: MinIO accepts the abort rule and leaves it out of what it stores.
        kept = "<DaysAfterInitiation>2</DaysAfterInitiation>" in stored
        print(f"abort-incomplete rule kept by the server: {kept}", flush=True)

        # 2. The server, fake runner, bucket on.
        jobs = work / "jobs"
        serve_env = os.environ | {
            "OOM_UPLOAD_S3_ENDPOINT": endpoint,
            "OOM_UPLOAD_S3_REGION": REGION,
            "OOM_UPLOAD_S3_BUCKET": BUCKET,
            "OOM_UPLOAD_S3_ACCESS_KEY": ACCESS,
            "OOM_UPLOAD_S3_SECRET_KEY": SECRET,
            "OOM_UPLOAD_S3_PATH_STYLE": "true",
            "OOM_CACHE_DIR": str(work / "cache"),
        }
        serve_log = work / "serve.log"
        serve = subprocess.Popen(
            [*SERVE, "--jobs", str(jobs), "--port", str(web_port)],
            cwd=repo,
            env=serve_env,
            stdout=serve_log.open("w"),
            stderr=subprocess.STDOUT,
        )
        up = wait_http(f"{origin}/api/health", 30)
        log_text = serve_log.read_text()
        if not claim("serve answers", up, origin):
            print(log_text)
            return
        line = f"uploads go through the bucket {BUCKET}"
        claim("start-up line names the bucket", line in log_text, line)
        with urllib.request.urlopen(f"{origin}/api/health") as r:
            claim("/api/health says bucket: true", json.load(r).get("bucket") is True)

        # 3. The backup.
        zip_path = work / "upload" / "demo-backup.zip"
        zip_path.parent.mkdir()
        t0 = time.monotonic()
        make_backup(zip_path, args.size_mib)
        size = zip_path.stat().st_size
        source_sha = sha256(zip_path)
        print(f"backup: {size} bytes, made in {time.monotonic() - t0:.1f} s", flush=True)
        print(f"sha256 sent:     {source_sha}", flush=True)
        claim("backup is over 100 MB", size > 100 * 10**6, f"{size} bytes")

        # 4. The browser.
        requests: list[tuple[str, str]] = []
        console: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            print(f"Chromium {browser.version}", flush=True)
            page = browser.new_page()
            page.on(
                "request",
                lambda req: (
                    requests.append((req.method, req.url)) if req.url.startswith(endpoint) else None
                ),
            )
            page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: console.append(f"pageerror: {e}"))
            page.goto(origin + "/")
            file_input = page.locator(".zone-s3 input[type=file]")
            file_input.wait_for(state="attached", timeout=30_000)
            t1 = time.monotonic()
            file_input.set_input_files(str(zip_path))
            job = None
            end = time.monotonic() + args.timeout
            while time.monotonic() < end:
                with urllib.request.urlopen(f"{origin}/api/jobs") as r:
                    listed = json.load(r)["jobs"]
                if listed:
                    job = listed[0]
                    if job.get("state") != "uploading":
                        break
                time.sleep(0.5)
            took = time.monotonic() - t1
            screen = page.inner_text("body")
            browser.close()
        state = job.get("state") if job else None
        if not claim("job is uploaded", state == "uploaded", f"state {state}, {took:.1f} s"):
            print(json.dumps(job, indent=1) if job else "no job", flush=True)
            print(screen[:2000])
            return
        print(f"upload to job: {took:.1f} s ({size / MIB / took:.0f} MiB/s)", flush=True)

        # 5. The checks.
        landed = jobs / job["id"] / "backup.zip"
        landed_sha = sha256(landed) if landed.exists() else "missing"
        print(f"sha256 received: {landed_sha}", flush=True)
        claim("job folder's backup.zip has the same SHA-256", landed_sha == source_sha)
        parts = [u for m, u in requests if m == "PUT" and "partNumber=" in u]
        single = [u for m, u in requests if m == "PUT" and "partNumber=" not in u]
        posts = [u for m, u in requests if m == "POST"]
        print(f"to MinIO: {len(parts)} part PUTs, {len(single)} plain PUTs, {len(posts)} POSTs")
        claim("multipart: more than one part PUT", len(parts) > 1, f"{len(parts)} parts")
        claim("no plain single PUT", not single)
        left = bucket.list_objects("")
        claim("bucket holds no object afterwards", not left, f"{len(left)} objects")
        claim("no unfinished multipart upload", open_multipart_uploads(bucket) == 0)
        claim("no browser console errors", not console, "; ".join(console)[:300])
    finally:
        stop(serve)
        stop(minio)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--minio", required=True, help="the minio server binary")
    ap.add_argument("--size-mib", type=int, default=120, help="filestore bytes, MiB")
    ap.add_argument("--timeout", type=float, default=300, help="seconds for the upload")
    ap.add_argument("--keep", action="store_true", help="keep the temp folder")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="oom-bucket-spike-"))
    started = time.monotonic()
    try:
        run(args, work)
    finally:
        if args.keep:
            print(f"kept {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(f"\n{'claim':<52} result")
    for name, ok, _ in results:
        print(f"{name:<52} {'PASS' if ok else 'FAIL'}")
    passed = bool(results) and all(ok for _, ok, _ in results)
    print(f"\n{'PASS' if passed else 'FAIL'} in {time.monotonic() - started:.1f} s")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
