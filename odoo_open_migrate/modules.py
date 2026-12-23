"""Sort a backup's installed modules: Odoo's own, OCA's, and the rest.

Odoo's own modules are the ones on OpenUpgrade's coverage lists for the hops
from source to target, followed under their new name when a hop merged or
renamed them (as `check.trace` does). OpenUpgrade upgrades those; they need
no code from anyone.

A module a hop renames to one that is not Odoo's (`Hop.renamed`) is an app
under its new name: Odoo dropped spreadsheet_dashboard_purchase in 18.0 and
OCA went on with it. Without that code it would stay `to upgrade` for good.

Every other module is an app, and an app needs its code for the target
version before any hop runs (docs/plan.md 3.6):

- `oca`: PyPI has `odoo-addon-<module>` with a release for the target
  series. The tool fetches it itself and asks nothing.
- `other`: a vendor's app or code written for this customer. The person
  points to its new code (sources.py) or leaves it out.
"""

import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from .check import trace
from .coverage import Hop, load_hop
from .hops import plan
from .job import App

PYPI_URL = "https://pypi.org/pypi/{name}/json"
PYPI_TIMEOUT = 10  # seconds
PYPI_MAX_BYTES = 5 * 1024 * 1024  # an answer larger than this is not read
PYPI_WORKERS = 8
CACHE_SECONDS = 600  # what PyPI said is kept 10 minutes, in this process

_cache: dict[str, tuple[float, list[str]]] = {}
_cache_lock = threading.Lock()

_SERIES = re.compile(r"^(\d+)\.0$")
_FINAL = re.compile(r"^\d+(?:\.\d+)*$")

NEEDS_CODE = "Not from Odoo or OCA: add its code for {target}, or leave it out of the upgrade."


class Unreachable(Exception):
    """A source we must ask did not answer. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def _major(series: str) -> int:
    match = _SERIES.match(series)
    if not match:
        raise ValueError(f"not a major series: {series!r} (expected like '19.0')")
    return int(match.group(1))


def _hops(source: str, target: str) -> list[Hop]:
    if source == target:
        # On the target already. No hop: only the target's own modules tell an app apart. A
        # module Odoo dropped on the way here (hr_contract) has no code on the target.
        table = load_hop(_major(target))
        own = {name: row for name, row in table.rows.items() if not row.new}
        return [replace(table, rows=own, renamed={})]
    return [load_hop(int(a.split(".")[0])) for a, _ in plan(_major(source), _major(target))]


def _is_odoo(module: str, hops: list[Hop]) -> bool:
    """On OpenUpgrade's list on some hop, under the name it has there."""
    verdict = trace(module, hops)
    return any(step.module in hop.rows for step, hop in zip(verdict.steps, hops, strict=True))


def community_modules(series: str) -> set[str]:
    """The names of Odoo's own Community modules on `series`, from OpenUpgrade's list."""
    return {name for name, row in load_hop(_major(series)).rows.items() if not row.new}


def app_name(module: str, hops: list[Hop]) -> str:
    """The name `module` has as an app on the target, or "" when it is Odoo's own."""
    name = module
    for hop in hops:
        name = hop.renamed.get(name, name)
    return name if name != module or not _is_odoo(module, hops) else ""


def pypi_releases(module: str) -> list[str]:
    """Release versions of `odoo-addon-<module>` on PyPI; [] when there is no such package.

    An answer is kept for CACHE_SECONDS; a failure is not kept.
    """
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(module)
    if hit and now - hit[0] < CACHE_SECONDS:
        return list(hit[1])
    releases = _ask_pypi(module)
    with _cache_lock:
        _cache[module] = (now, releases)
    return list(releases)


def _ask_pypi(module: str) -> list[str]:
    name = "odoo-addon-" + module.replace("_", "-")
    request = urllib.request.Request(
        PYPI_URL.format(name=name), headers={"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=PYPI_TIMEOUT) as response:
            raw = response.read(PYPI_MAX_BYTES + 1)
        if len(raw) > PYPI_MAX_BYTES:
            raise Unreachable("pypi_unreachable", f"PyPI's answer for {name} is too large")
        data = json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return []
        raise Unreachable("pypi_unreachable", f"PyPI answered {exc.code} for {name}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise Unreachable("pypi_unreachable", f"could not ask PyPI about {name} ({exc})") from None
    releases = data.get("releases") if isinstance(data, dict) else None
    if not isinstance(releases, dict):
        raise Unreachable("pypi_unreachable", f"PyPI's answer for {name} has no releases")
    return list(releases)


def oca_release(versions: list[str], target: str) -> str:
    """The newest final release for the target series ("19.0.1.2.0"), or ""."""
    prefix = target + "."
    finals = [v for v in versions if v.startswith(prefix) and _FINAL.match(v)]
    if not finals:
        return ""
    return max(finals, key=lambda v: tuple(int(p) for p in v.split(".")))


def sort_apps(
    modules: dict[str, str],
    source: str,
    target: str,
    pypi: Callable[[str], list[str]] | None = None,
) -> list[App]:
    """The installed modules that are not Odoo's own on the target, each as an App, sorted by name.

    `modules` is the backup manifest's {name: version}; `source` and `target`
    are series like "16.0" and "19.0". Raises `hops.NoWay` when there is no
    way between them and `Unreachable` when PyPI does not answer. PyPI is
    asked about several apps at a time.
    """
    ask = pypi or pypi_releases
    hops = _hops(source, target)
    named = {m: app_name(m, hops) for m in modules}
    old = {new: m for m, new in named.items() if new and (new != m)}
    candidates = sorted({new for new in named.values() if new})
    with ThreadPoolExecutor(max_workers=PYPI_WORKERS) as pool:
        releases = list(pool.map(ask, candidates))
    apps = []
    for module, found in zip(candidates, releases, strict=True):
        version, was = oca_release(found, target), old.get(module, "")
        if version:
            apps.append(App(module, "oca", state="found", source="oca", version=version, was=was))
        else:
            apps.append(App(module, "other", detail=NEEDS_CODE.format(target=target), was=was))
    return apps


def odoo_modules_not_analysed(modules: dict[str, str], source: str, target: str) -> list[dict]:
    """Odoo's own modules that OpenUpgrade has not analysed on some hop: {module, hop}.

    They do not block the upgrade; the tool shows them as watched by the AI.
    One entry per module, for its first such hop.
    """
    hops = _hops(source, target) if source != target else []
    found = []
    for module in sorted(modules):
        if app_name(module, hops):
            continue
        verdict = trace(module, hops)
        step = next((s for s in verdict.steps if s.status == "not analysed"), None)
        if step:
            found.append({"module": module, "hop": step.hop})
    return found
