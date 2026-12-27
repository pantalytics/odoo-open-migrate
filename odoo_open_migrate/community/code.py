"""The open apps' code: whole repositories at a pinned commit in, only what is needed out.

`repos.json` pins every repository we install from, and every Python package their
modules ask for. The runner checks the repositories out (its cache, by commit); `gather`
copies the modules to install and what they depend on into one folder of the job. Only
those: an addons path with a whole OCA repository on it installs every module there that
says `auto_install` as soon as its dependencies are met. Of our own repositories `beside`
names those: Open Rental's module for Repairs belongs with a customer who has Repairs.
"""

import json
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from ..runner import RunError
from ..sources import MANIFEST, CodeRefused, read_manifest

PINS = Path(__file__).parent / "repos.json"
REASON = "open_app_missing"
OURS = "https://github.com/pantalytics/"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class Module:
    name: str
    version: str
    repo: str
    commit: str


def pins() -> dict:
    """{"repos": {url: commit}, "pip": {package: version}}"""
    return json.loads(PINS.read_text())


def beside(
    install: list[str],
    repos: dict[str, tuple[str, Path]],
    installed: set[str],
    never: set[str] = frozenset(),
) -> list[str]:
    """Our modules that install themselves beside what is there: every module such a module
    waits for is in the backup (`installed`) or comes with `install`. `never` are the ones left
    out for a reason of their own (`WITH` in plan.py)."""
    ours = {}
    for url, (_commit, folder) in repos.items():
        if url.startswith(OURS):
            for path in sorted(folder.glob(f"*/{MANIFEST}")):
                manifest = _manifest(path.parent)
                if manifest.get("auto_install"):
                    ours.setdefault(path.parent.name, manifest)
    there, out = set(installed), []

    def comes(names) -> None:
        todo = list(names)
        while todo:
            if (name := todo.pop()) not in there:
                there.add(name)
                found = [
                    p / name for _commit, p in repos.values() if (p / name / MANIFEST).is_file()
                ]
                todo += _manifest(found[0]).get("depends", []) if found else []

    comes(install)
    while found := [
        name
        for name, manifest in ours.items()
        if name not in there and name not in never and _waits_for(manifest) <= there
    ]:
        out += found
        comes(found)
    return out


def _manifest(folder: Path) -> dict:
    try:
        return read_manifest(folder)
    except CodeRefused as exc:
        raise RunError(REASON, exc.detail) from None


def _waits_for(manifest: dict) -> set[str]:
    """`auto_install` is True for everything a module depends on, or a list of a part of it."""
    auto = manifest["auto_install"]
    return set(manifest.get("depends", []) if auto is True else auto)


def gather(
    install: list[str], repos: dict[str, tuple[str, Path]], core: set[str], dest: Path
) -> tuple[list[Module], list[str]]:
    """Copy `install` and what it needs into `dest`; (the modules, the pinned packages).

    `repos` is {url: (commit, checkout)}, looked through in order; `core` the modules
    Odoo Community has itself.
    """
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    todo, seen, out, python = list(install), set(), [], set()
    while todo:
        name = todo.pop(0)
        if name in seen or name in core:
            continue
        seen.add(name)
        found = next(((u, c, p / name) for u, (c, p) in repos.items() if (p / name).is_dir()), None)
        if not found:
            raise RunError(REASON, f"{name} is in none of the open apps' repositories")
        url, commit, folder = found
        manifest = _manifest(folder)
        todo += manifest.get("depends", [])
        python |= set(manifest.get("external_dependencies", {}).get("python", []))
        shutil.copytree(folder, dest / name, ignore=shutil.ignore_patterns(".git", "tests"))
        # Modules import their tests nowhere but in tests/; Odoo loads that folder only to test.
        out.append(Module(name, str(manifest.get("version", "")), url, commit))
    return sorted(out, key=lambda m: m.name), packages(python)


def packages(python: set[str]) -> list[str]:
    known = pins()["pip"]
    out = []
    for name in sorted(python):
        plain = re.split(r"[<>=!~ \[;]", name)[0]
        if not _NAME.match(plain) or plain not in known:
            raise RunError(REASON, f"the Python package {plain!r} has no pinned version")
        if known[plain]:  # "" is a package Odoo's image already has
            out.append(f"{plain}=={known[plain]}")
    return out


def as_dicts(modules: list[Module]) -> list[dict]:
    return [asdict(m) for m in modules]
