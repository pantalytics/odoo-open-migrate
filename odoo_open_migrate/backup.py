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
from dataclasses import dataclass
from pathlib import Path

# The editions Odoo knows. `web_enterprise` is installed on every Enterprise
# database (it is a dependency of the Enterprise web client), and an
# Enterprise build's version string ends in `+e`.
COMMUNITY = "community"
ENTERPRISE = "enterprise"

_MAJOR = re.compile(r"^(saas~)?(\d+)\.(\d+)")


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


def read(path: Path) -> Backup:
    """Read a backup zip. Raises `Refused` with a fixed reason when it is not one."""
    if not zipfile.is_zipfile(path):
        raise Refused("not_a_zip", f"{path.name} is not a zip file")
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise Refused("no_manifest", "the zip has no manifest.json at its top")
        if "dump.sql" not in names:
            raise Refused("no_dump", "the zip has no dump.sql at its top")
        return read_manifest(names, zf.read("manifest.json"))
