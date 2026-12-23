"""Sort a backup's installed modules: Odoo's own, OCA's, and the rest.

Odoo's own modules are the ones the target version has code for in Odoo
Community's repository (`coverage.load_odoo`), followed under their new name
when a hop merged or renamed them. OpenUpgrade upgrades those; they need no
code from anyone. OpenUpgrade's lists alone do not do: they miss modules.

A module that was Odoo's own and has no code on the target (Odoo dropped
payment_alipay in 18.0) is an app from there on: without code it would stay
`to upgrade` for good. The person hears that Odoo dropped it.

A module a hop renames to one that is not Odoo's (`Hop.renamed`) is an app
under its new name: Odoo dropped spreadsheet_dashboard_purchase in 18.0 and
OCA went on with it. Without that code it would stay `to upgrade` for good.

Every other module is an app, and an app needs its code for the target
version before any hop runs (docs/plan.md 3.6):

- `oca`: PyPI has `odoo-addon-<module>` with a release for the target
  series. The tool fetches it itself and asks nothing.
- `theme`: one of Odoo's own website themes, in a repository of their own.
  The tool fetches it itself too (themes.py).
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
from dataclasses import dataclass

from .check import NOT_ANALYSED, trace
from .coverage import Hop, load_hop, load_odoo, load_themes, odoo_modules
from .hops import OLDEST, plan
from .job import App
from .themes import REPO as THEMES

PYPI_URL = "https://pypi.org/pypi/{name}/json"
PYPI_TIMEOUT = 10  # seconds
PYPI_MAX_BYTES = 5 * 1024 * 1024  # an answer larger than this is not read
PYPI_WORKERS = 8
CACHE_SECONDS = 600  # what PyPI said is kept 10 minutes, in this process

_cache: dict[str, tuple[float, list[str]]] = {}
_cache_lock = threading.Lock()

_SERIES = re.compile(r"^(\d+)\.0$")
_FINAL = re.compile(r"^\d+(?:\.\d+)*$")

DROPPED = (
    "Odoo {since} does not have it any more, and OCA has no release of it for {target}: "
    "add its code for {target}, or leave it out of the upgrade."
)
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
    """The version hops; none when the backup is on the target already."""
    if source == target:
        return []
    return [load_hop(int(a.split(".")[0])) for a, _ in plan(_major(source), _major(target))]


def community_modules(series: str) -> frozenset[str]:
    """The names of Odoo's own Community modules on `series`: Odoo's repository, with what
    the version had since its release, and OpenUpgrade's list."""
    return odoo_modules(_major(series))


@dataclass(frozen=True)
class Place:
    """Where an installed module is on the target."""

    name: str
    odoo: bool  # Odoo Community has code for it there
    dropped: str = ""  # the first version Odoo does not have it in, when it was Odoo's own


def place(module: str, source: str, target: str) -> Place:
    name, dropped = module, ""
    for hop in _hops(source, target):
        after = hop.becomes(name)
        if name in odoo_modules(hop.source) and after not in load_odoo(hop.target).modules:
            dropped = dropped or f"{hop.target}.0"
        name = after
    if name in load_odoo(_major(target)).modules:
        return Place(name, True)
    if source == target and any(name in odoo_modules(v) for v in range(OLDEST, _major(target) + 1)):
        dropped = target  # still installed, from an earlier version
    return Place(name, False, dropped)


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
    places = {m: p for m in modules if not (p := place(m, source, target)).odoo}
    old = {p.name: m for m, p in places.items()}
    themes = load_themes(_major(target))
    candidates = sorted(set(old) - themes.modules)
    with ThreadPoolExecutor(max_workers=PYPI_WORKERS) as pool:
        releases = list(pool.map(ask, candidates))
    apps = [
        App(name, "theme", state="found", source=f"{THEMES}@{themes.commit}", version=target)
        for name in set(old) & themes.modules
    ]
    for module, found in zip(candidates, releases, strict=True):
        version, before = oca_release(found, target), old[module]
        was = before if before != module else ""
        if version:
            apps.append(App(module, "oca", state="found", source="oca", version=version, was=was))
            continue
        since = places[before].dropped
        detail = DROPPED if since else NEEDS_CODE
        apps.append(App(module, "other", detail=detail.format(since=since, target=target), was=was))
    return sorted(apps, key=lambda a: a.module)


def odoo_modules_not_analysed(modules: dict[str, str], source: str, target: str) -> list[dict]:
    """Odoo's own modules that OpenUpgrade has not analysed on some hop: {module, hop}.

    They do not block the upgrade; the tool shows them as watched by the AI.
    One entry per module, for its first such hop.
    """
    hops = _hops(source, target)
    found = []
    for module in sorted(modules):
        if not place(module, source, target).odoo:
            continue
        step = next((s for s in trace(module, hops).steps if s.status == NOT_ANALYSED), None)
        if step:
            found.append({"module": module, "hop": step.hop})
    return found
