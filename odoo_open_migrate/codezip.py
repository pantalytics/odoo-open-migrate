"""The code a person gave as a zip, packed again for the program that builds the new server.

An app from a repository has its address in the handover; a zip was only ever here. What leaves
is what was checked and run (`sources._place`), not the file as it came in: the module folder at
the top, no links, no compiled Python. The same folder makes the same bytes, so a size and a
SHA-256 given with one handover fit the next.
"""

import contextlib
import hashlib
import secrets
import zipfile
from pathlib import Path

from .job import FULL, NO_ROOM, PipelineError, is_file
from .sources import code_dir

ZIP = "zip"  # App.source of an app whose code came as one
_WHEN = (1980, 1, 1, 0, 0, 0)


def path_of(job_dir: Path, module: str) -> Path:
    return Path(job_dir) / "code" / f"{module}.zip"


def pack(job_dir: Path, module: str) -> Path:
    """`<job>/code/<module>.zip`, made when it is asked for first."""
    dest, folder = path_of(job_dir, module), code_dir(job_dir, module) / module
    if is_file(dest):
        return dest
    if not folder.is_dir():
        raise PipelineError("no_code", f"The code of {module} is gone.", 404)
    tmp = dest.with_name(f".{module}-{secrets.token_hex(4)}.zip")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(folder.rglob("*")):
                if "__pycache__" in path.parts or path.suffix == ".pyc" or not is_file(path):
                    continue
                name = path.relative_to(folder.parent).as_posix()
                zf.writestr(zipfile.ZipInfo(name, _WHEN), path.read_bytes(), zipfile.ZIP_DEFLATED)
        tmp.replace(dest)
    except OSError as exc:
        if exc.errno in FULL:
            raise NO_ROOM from None
        raise
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
    return dest


def described(path: Path) -> dict:
    """`{filename, size, sha256}`, as the handover gives them beside the link."""
    with path.open("rb") as fh:
        sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
    return {"filename": path.name, "size": path.stat().st_size, "sha256": sha256}
