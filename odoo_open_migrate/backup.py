"""What an Odoo backup zip says about itself.

Odoo's database manager (Backup, "zip (includes filestore)") writes
`dump.sql`, a `filestore/` folder and `manifest.json` (`odoo/service/db.py`,
`dump_db`; the manifest is `dump_db_manifest`). The manifest carries the
version the database runs and every installed module with its version.
Odoo's own restore (`restore_db`) reads only `dump.sql` and `filestore/`.

Not every host writes the manifest (docs/spikes/backup_formats.md):

- Cloudpepper's download is `dump.sql` and `filestore/` with no
  manifest.json (measured 2026-12-21 on a 19.0 Community download).
- Odoo.sh: its documentation says a backup "includes the database dump, the
  filestore (attachments and binary fields), logs, and sessions", and that
  Import Database takes the Backups tab's download beside the database
  manager's. It does not say whether the zip carries manifest.json, and no
  real Odoo.sh download has been measured here.

With a manifest, that is read and the dump is not opened. Without one but
with `dump.sql`, the installed modules and the version are read from the
dump's `ir_module_module` table (`backup_dump.py`). A zip that is neither
is refused with its own reason, never guessed at.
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
MAX_MANIFEST = 1024**2  # Odoo's manifest of 5000 modules is about 200 KiB
# A zip bomb: what the zip says it unpacks to, against what it is. A backup of
# text and attachments unpacks to a few times its size; Deflate cannot pass
# about 1030 to 1 on any entry.
MAX_UNPACKED = 100 * 1024**3
MAX_TOTAL_RATIO = 50
MAX_ENTRY_RATIO = 200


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
        _not_a_bomb(zf, path.stat().st_size, called)
        names = zf.namelist()
        if "manifest.json" not in names:
            if "dump.sql" not in names:
                raise Refused("no_manifest", f"{called} has no manifest.json at its top")
            from .backup_dump import read_dump  # it imports this module

            return from_dump(names, read_dump(zf, called))
        if "dump.sql" not in names:
            raise Refused("no_dump", f"{called} has no dump.sql at its top")
        if zf.getinfo("manifest.json").file_size > MAX_MANIFEST:
            raise Refused("manifest_unreadable", f"manifest.json is over {MAX_MANIFEST} bytes")
        try:
            with zf.open("manifest.json") as fh:
                raw = fh.read(MAX_MANIFEST + 1)
        except _ZIP_ERRORS as exc:
            raise Refused(
                "manifest_unreadable", f"manifest.json cannot be read from the zip ({exc})"
            ) from None
        if len(raw) > MAX_MANIFEST:
            raise Refused("manifest_unreadable", f"manifest.json is over {MAX_MANIFEST} bytes")
        return read_manifest(names, raw)


def _not_a_bomb(zf: zipfile.ZipFile, size: int, called: str) -> None:
    """`zip_too_large_unpacked` when the zip says it unpacks to far more than it is.

    zipfile stops every entry at the size its header declares, so these sums
    bound what reading the zip can ever unpack."""
    total = 0
    for info in zf.infolist():
        total += info.file_size
        packed = max(info.compress_size, 1)
        if info.file_size > MAX_ENTRY_RATIO * packed and info.file_size > 1024**2:
            raise Refused(
                "zip_too_large_unpacked",
                f"{called} has an entry that unpacks to more than {MAX_ENTRY_RATIO} times its size",
            )
    if total > MAX_UNPACKED or total > MAX_TOTAL_RATIO * max(size, 1):
        raise Refused(
            "zip_too_large_unpacked",
            f"{called} unpacks to {total} bytes, more than we unpack for a backup of its size",
        )


def from_dump(names: list[str], installed: dict[str, str | None]) -> Backup:
    """A Backup from the installed modules in dump.sql; base's version is the database's."""
    if not installed:
        raise Refused("no_modules", "dump.sql lists no installed modules")
    base = installed.get("base")
    if not base:
        raise Refused("version_unknown", "dump.sql has no installed base module with a version")
    match = _MAJOR.match(base.strip())
    if not match:
        raise Refused(
            "version_unknown", f"base's version in dump.sql is not one of Odoo's ({base})"
        )
    major, minor, saas = int(match.group(2)), int(match.group(3)), bool(match.group(1))
    modules = {k: v or "" for k, v in installed.items()}
    version = f"saas~{major}.{minor}" if saas else f"{major}.{minor}"
    return Backup(
        version=version,
        major=major,
        minor=minor,
        saas=saas,
        edition=edition_of({"version": base}, modules),
        modules=modules,
        has_filestore=any(n.startswith("filestore/") for n in names),
    )
