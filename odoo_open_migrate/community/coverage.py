"""What takes over from each Odoo Enterprise module on Community 19.0.

`data/enterprise.json` holds the answers. `apps` says per app what comes in its place;
`modules` and then `patterns` (first match wins) say which app a module belongs to, or
"not_needed" for a screen or glue nothing is lost with. `looked_at` has the commits the
modules under `install` were found on. A module the file does not know is "lost" under
its own name: never a guess. `data/enterprise_next.json` has the apps of ours that are to come.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cache
from importlib import resources

REPLACED, PARTLY, NOT_NEEDED, LOST = "replaced", "partly", "not_needed", "lost"
UNKNOWN = "We do not know this module. Its data is in the export only."
SCREENS = "Screens and links between apps. Nothing is lost without them."


@dataclass(frozen=True)
class App:
    app: str
    verdict: str
    install: tuple[str, ...]
    repos: tuple[str, ...]
    note: str
    modules: tuple[str, ...]  # the installed Enterprise modules it answers for


def _read(*path: str) -> dict:
    shipped = resources.files("odoo_open_migrate").joinpath(*path)
    return json.loads(shipped.read_text(encoding="utf-8"))


def arrived(upcoming: dict, ours: dict[str, str], pinned: Iterable[str]) -> dict[str, dict]:
    """The apps of `enterprise_next.json` whose code is there: `ours` knows the repository of every
    module of ours they install, and that and what else they need is `pinned`."""
    found = {}
    for key, entry in upcoming["apps"].items():
        homes = [ours.get(m) for m in entry["install"] if m.startswith("pan_")]
        repos = list(dict.fromkeys([*homes, *entry["repos"]]))
        if set(repos) <= set(pinned):
            found[key] = entry | {"repos": repos}
    return found


@cache
def table() -> dict:
    """`enterprise.json`, with what `enterprise_next.json` says of the apps that arrived."""
    whole, upcoming = _read("data", "enterprise.json"), _read("data", "enterprise_next.json")
    pins = _read("community", "repos.json")["repos"]
    apps = arrived(upcoming, _read("data", "ours.json"), pins)
    modules = {m: key for m, key in upcoming["modules"].items() if key in apps}
    return whole | {"apps": whole["apps"] | apps, "modules": whole["modules"] | modules}


def app_key(module: str) -> str | None:
    """The app a module belongs to, NOT_NEEDED, or None when the table does not know it."""
    if module in table()["modules"]:
        return table()["modules"][module]
    return next((key for glob, key in table()["patterns"] if fnmatchcase(module, glob)), None)


def look_up(modules: Iterable[str]) -> list[App]:
    """The installed Enterprise `modules`, grouped per app, in the table's order: the apps,
    then modules we do not know, then what is not needed."""
    groups: dict[str, list[str]] = {}
    unknown = []
    for module in sorted(set(modules)):
        key = app_key(module)
        groups.setdefault(key, []).append(module) if key else unknown.append(module)
    apps = [
        App(
            app=entry["app"],
            verdict=entry["verdict"],
            install=tuple(entry["install"]),
            repos=tuple(entry["repos"]),
            note=entry["note"],
            modules=tuple(groups[key]),
        )
        for key, entry in table()["apps"].items()
        if key in groups
    ]
    apps += [App(module, LOST, (), (), UNKNOWN, (module,)) for module in unknown]
    if NOT_NEEDED in groups:
        apps.append(App("Screens", NOT_NEEDED, (), (), SCREENS, tuple(groups[NOT_NEEDED])))
    return apps
