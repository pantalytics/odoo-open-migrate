"""Moving a backup's bytes between the zip and the job's containers, streamed.

Nothing is unpacked on the worker's disk: `dump.sql` is piped into `psql`,
the filestore goes in and out as a tar through `docker cp -`, and `pg_dump`
is piped into the result zip. A 20 GiB backup needs its own size on disk
once, not twice.
"""

import contextlib
import shutil
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path

from . import RunError
from .logtail import redact

CHUNK = 1 << 20


def last_line(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else "no output"


def popen(cmd: list[str], **kwargs) -> subprocess.Popen:
    try:
        return subprocess.Popen(cmd, **kwargs)
    except FileNotFoundError:
        raise RunError("docker_missing", "the docker command is not installed") from None


def pipe_in(cmd: list[str], source, fh, log: Path, reason: str) -> None:
    """Copy `source` into the stdin of `cmd`; its output goes to the log."""
    fh.flush()
    proc = popen(cmd, stdin=subprocess.PIPE, stdout=fh, stderr=subprocess.STDOUT)
    try:
        with contextlib.suppress(BrokenPipeError):
            shutil.copyfileobj(source, proc.stdin, CHUNK)
    finally:
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.close()
    if proc.wait() != 0:
        fh.flush()
        last = last_line(log.read_text(errors="replace"))
        raise RunError(reason, f"{cmd[4] if len(cmd) > 4 else cmd[0]} stopped: {redact(last)}")


def tar_filestore(zf: zipfile.ZipFile, stream) -> None:
    """The zip's `filestore/` as a tar on `stream`, paths relative to the filestore."""
    with tarfile.open(fileobj=stream, mode="w|") as tar:
        seen: set[str] = set()
        for info in zf.infolist():
            if not info.filename.startswith("filestore/") or info.is_dir():
                continue
            rel = info.filename[len("filestore/") :]
            parts = rel.split("/")
            if any(p in ("", ".", "..") for p in parts):
                raise RunError("restore_failed", "the filestore has a path that leaves it")
            for i in range(1, len(parts)):
                folder = "/".join(parts[:i])
                if folder not in seen:
                    seen.add(folder)
                    entry = tarfile.TarInfo(folder)
                    entry.type, entry.mode = tarfile.DIRTYPE, 0o755
                    tar.addfile(entry)
            entry = tarfile.TarInfo(rel)
            entry.size, entry.mode = info.file_size, 0o644
            entry.mtime = int(time.mktime((*info.date_time, 0, 0, -1)))
            with zf.open(info) as src:
                tar.addfile(entry, src)


def untar_filestore(stream, zf: zipfile.ZipFile) -> int:
    """`docker cp`'s tar of one filestore folder into the zip as `filestore/...`."""
    count = 0
    with tarfile.open(fileobj=stream, mode="r|") as tar:
        for member in tar:
            if not member.isfile() or "/" not in member.name:
                continue
            rel = member.name.split("/", 1)[1]
            src = tar.extractfile(member)
            with zf.open(f"filestore/{rel}", "w", force_zip64=True) as out:
                shutil.copyfileobj(src, out, CHUNK)
            count += 1
    return count


def dump_into(cmd: list[str], zf: zipfile.ZipFile, name: str, fh) -> int:
    """Write the stdout of `cmd` into the zip as `name`; the exit code."""
    proc = popen(cmd, stdout=subprocess.PIPE, stderr=fh)
    with zf.open(name, "w", force_zip64=True) as out:
        shutil.copyfileobj(proc.stdout, out, CHUNK)
    return proc.wait()
