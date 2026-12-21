"""What an Odoo backup zip says about itself.

Odoo's Backup button (Database Manager, "zip (includes filestore)") writes
`dump.sql`, a `filestore/` folder and `manifest.json`. The manifest carries
the version the database runs and every installed module with its version
(`odoo/service/db.py`, `dump_db_manifest`). Cloudpepper's and Odoo.sh's
downloads are the same format.

Nothing here opens the dump: the manifest and the list of names in the zip
are enough to say what the database is. A zip that is not one of Odoo's is
refused with its own reason, never guessed at.
"""

import json
import re
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

# The editions Odoo knows. `web_enterprise` is installed on every Enterprise
# database (it is a dependency of the Enterprise web client), and an
# Enterprise build's version string ends in `+e`.
COMMUNITY = "community"
ENTERPRISE = "enterprise"

_MAJOR = re.compile(r"^(saas~)?(\d+)\.(\d+)")
# Odoo's module names: lower-case letters, digits and underscores. A name is
# a folder name later (the job's code folder), so nothing else is taken.
_MODULE = re.compile(r"^[a-z0-9_]{1,100}$")
MAX_MODULES = 5000


class Refused(Exception):
    """The zip cannot be read as an Odoo backup. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Backup:
    version: str
    major: int
    minor: int
    saas: bool
    edition: str
    modules: dict[str, str]
    has_filestore: bool

    @property
    def series(self) -> str:
        return f"saas~{self.major}.{self.minor}" if self.saas else f"{self.major}.{self.minor}"


def parse_version(manifest: dict) -> tuple[int, int, bool]:
    """(major, minor, saas) from the manifest's `major_version` or `version`."""
    for key in ("major_version", "version"):
        value = manifest.get(key)
        if isinstance(value, str):
            match = _MAJOR.match(value.strip())
            if match:
                return int(match.group(2)), int(match.group(3)), bool(match.group(1))
    info = manifest.get("version_info")
    if isinstance(info, list) and len(info) >= 2 and all(isinstance(x, int) for x in info[:2]):
        # version_info is (major, minor, ...); a SaaS build has a minor above 0.
        return info[0], info[1], info[1] != 0
    raise Refused("version_unknown", "the manifest names no Odoo version")


def edition_of(manifest: dict, modules: dict[str, str]) -> str:
    version = str(manifest.get("version", ""))
    if "web_enterprise" in modules or version.endswith("+e"):
        return ENTERPRISE
    return COMMUNITY


def read_manifest(names: list[str], raw: bytes) -> Backup:
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Refused("manifest_unreadable", f"manifest.json is not JSON ({exc})") from None
    if not isinstance(manifest, dict):
        raise Refused("manifest_unreadable", "manifest.json is not an object")
    modules = manifest.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise Refused("no_modules", "manifest.json lists no installed modules")
    if len(modules) > MAX_MODULES:
        raise Refused("too_many_modules", f"manifest.json lists more than {MAX_MODULES} modules")
    bad = sorted(k for k in modules if not isinstance(k, str) or not _MODULE.match(k))
    if bad:
        raise Refused(
            "bad_module_name",
            f"manifest.json lists {len(bad)} module name(s) that are not Odoo module names",
        )
    modules = {str(k): str(v) for k, v in modules.items()}
    major, minor, saas = parse_version(manifest)
    return Backup(
        version=str(manifest.get("version", f"{major}.{minor}")),
        major=major,
        minor=minor,
        saas=saas,
        edition=edition_of(manifest, modules),
        modules=modules,
        has_filestore=any(n.startswith("filestore/") for n in names),
    )


# What a damaged, encrypted or unusual zip raises when it is opened or read:
# a bad header or CRC, a password (RuntimeError), a compression Python does
# not have (NotImplementedError), a cut-off file (EOFError, OSError).
_ZIP_ERRORS = (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zlib.error)


def the_file(name: str | None) -> str:
    """ "The file notes.zip": a sentence never starts with the name, so it is never capitalised."""
    return f"The file {name}" if name else "The file"


def read(path: Path, name: str | None = None) -> Backup:
    """Read a backup zip. Raises `Refused` with a fixed reason when it is not one.

    `name` is what the person calls the file (the uploaded file's name); the
    refusals say "The file" without one, never the name it has on the worker.
    """
    called = the_file(name)
    if not zipfile.is_zipfile(path):
        raise Refused("not_a_zip", f"{called} is not a zip")
    try:
        zf = zipfile.ZipFile(path)
    except _ZIP_ERRORS as exc:
        raise Refused("not_a_zip", f"{called} cannot be opened as a zip ({exc})") from None
    with zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise Refused("no_manifest", f"{called} has no manifest.json at its top")
        if "dump.sql" not in names:
            raise Refused("no_dump", f"{called} has no dump.sql at its top")
        try:
            raw = zf.read("manifest.json")
        except _ZIP_ERRORS as exc:
            raise Refused(
                "manifest_unreadable", f"manifest.json cannot be read from the zip ({exc})"
            ) from None
        return read_manifest(names, raw)
