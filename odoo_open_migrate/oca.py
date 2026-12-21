"""An OCA app's code for the target version, from its release on PyPI.

`modules.sort_apps` found the release (`odoo-addon-<module>`, the version
for the target series). When the run starts, before the restore, the
pipeline fetches each such app here (docs/plan.md 3.6: the tool fetches it
itself and asks nothing):

1. PyPI's JSON for that exact release names its wheel and the wheel's
   SHA-256 (https://pypi.org/pypi/odoo-addon-<name>/<version>/json).
2. The wheel is downloaded from files.pythonhosted.org and its SHA-256
   checked.
3. Only `odoo/addons/<module>/` is unpacked from it, with the same checks as
   a customer's zip (no absolute path, no `..`, no symlink, a size cap), and
   the manifest is verified with `sources.verify` (read, never run; the
   target version).
4. The module lands where the hops find it: `<job>/code/<module>/<module>/`.

Every failure is `FetchFailed` with the reason `oca_fetch_failed` and a
sentence; nothing falls back to another version or source.
"""

import hashlib
import io
import json
import shutil
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

from . import sources
from .job import App

RELEASE_URL = "https://pypi.org/pypi/{name}/{version}/json"
FILES_HOST = "files.pythonhosted.org"
TIMEOUT = 30  # seconds per request
MAX_JSON_BYTES = 5 * 1024 * 1024
MAX_WHEEL_BYTES = 100 * 1024 * 1024
REASON = "oca_fetch_failed"


class FetchFailed(Exception):
    """The OCA release could not be fetched or is not what it should be."""

    def __init__(self, detail: str):
        super().__init__(f"{REASON}: {detail}")
        self.reason = REASON
        self.detail = detail


Get = Callable[[str, int], bytes]


def package(module: str) -> str:
    return "odoo-addon-" + module.replace("_", "-")


def http_get(url: str, limit: int) -> bytes:
    """GET an https URL, at most `limit` bytes. Raises FetchFailed."""
    request = urllib.request.Request(url, headers={"User-Agent": "odoo-open-migrate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise FetchFailed(f"{urlparse(url).netloc} answered {exc.code} for {url}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise FetchFailed(f"could not download {url} ({exc})") from None
    if len(data) > limit:
        raise FetchFailed(f"{url} is larger than {limit // (1024 * 1024)} MB")
    return data


def wheel_link(module: str, version: str, get: Get | None = None) -> tuple[str, str]:
    """(download URL, SHA-256) of the release's wheel, from PyPI's JSON."""
    get = get or http_get
    name = package(module)
    raw = get(RELEASE_URL.format(name=name, version=version), MAX_JSON_BYTES)
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise FetchFailed(f"PyPI's answer for {name} {version} is not JSON") from None
    files = data.get("urls") if isinstance(data, dict) else None
    wheels = [
        f
        for f in files or []
        if isinstance(f, dict)
        and f.get("packagetype") == "bdist_wheel"
        and str(f.get("filename", "")).endswith(".whl")
    ]
    if not wheels:
        raise FetchFailed(f"PyPI has no wheel for {name} {version}")
    wheel = wheels[0]
    url = str(wheel.get("url", ""))
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != FILES_HOST:
        raise FetchFailed(f"the wheel of {name} {version} is not on {FILES_HOST}")
    digest = (wheel.get("digests") or {}).get("sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        raise FetchFailed(f"PyPI gives no SHA-256 for the wheel of {name} {version}")
    return url, digest.lower()


def unpack(wheel: bytes, module: str, into: Path) -> Path:
    """Unpack `odoo/addons/<module>/` from the wheel into `into`; return the module folder."""
    prefix = f"odoo/addons/{module}/"
    try:
        with zipfile.ZipFile(io.BytesIO(wheel)) as zf:
            members = [m for m in sources._safe_members(zf) if m.filename.startswith(prefix)]
            if not members:
                raise FetchFailed(f"the wheel holds no {prefix}")
            sources._extract(zf, members, into)
    except sources.CodeRefused as exc:
        raise FetchFailed(f"the wheel of {module} is refused: {exc.detail}") from None
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
        raise FetchFailed(f"the wheel of {module} cannot be unpacked ({exc})") from None
    return into / "odoo" / "addons" / module


def fetch(job_dir: Path, app: App, target: str, get: Get | None = None) -> App:
    """Put the OCA release of `app` in the job's code folder. Raises FetchFailed.

    `get` is `http_get` unless given (looked up at the call, so a test can
    replace the network edge).
    """
    get = get or http_get
    url, digest = wheel_link(app.module, app.version, get)
    wheel = get(url, MAX_WHEEL_BYTES)
    if hashlib.sha256(wheel).hexdigest() != digest:
        raise FetchFailed(f"the wheel of {app.module} {app.version} does not match PyPI's SHA-256")
    work = sources._workspace(job_dir)
    try:
        folder = unpack(wheel, app.module, work)
        try:
            sources.verify(folder, app.module, target)
        except sources.CodeRefused as exc:
            raise FetchFailed(f"the OCA release of {app.module}: {exc.detail}") from None
        sources._place(job_dir, app.module, folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return replace(app, detail="")
