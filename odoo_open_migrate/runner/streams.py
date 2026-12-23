"""Moving a backup's bytes between the zip and the job's containers, streamed.

Nothing is unpacked on the worker's disk: `dump.sql` is piped into `psql`,
the filestore goes in and out as a tar through `docker cp -`, and `pg_dump`
is piped into the result zip. A 20 GiB backup needs its own size on disk
once, not twice.

Every stream has a deadline (`bounded`): past it the process is killed and
the step fails with its reason. A stream that breaks (a pipe that closes, a
zip member that does not inflate, a tar that ends early) fails the same way,
with the process killed, never as a bare exception.
"""

import contextlib
import errno
import shutil
import subprocess
import tarfile
import threading
import time
import zipfile
import zlib
from pathlib import Path

from . import RunError
from .logtail import redact, tail

CHUNK = 1 << 20
# What psql answers in restricted mode (`\\restrict`) to any other meta-command.
RESTRICTED = "backslash commands are restricted"
# What a broken stream raises: pipes and files, tar, and a zip member that does not inflate.
STREAM_ERRORS = (OSError, EOFError, tarfile.TarError, zipfile.BadZipFile, zlib.error)

# Room comes back: a retry goes on from where the disk was full (runsteps.RETRYABLE).
NO_DISK = ("no_disk", "The disk of the worker is full. Make room, then try again.")


def last_line(text: str) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else "no output"


def popen(cmd: list[str], **kwargs) -> subprocess.Popen:
    try:
        return subprocess.Popen(cmd, **kwargs)
    except FileNotFoundError:
        raise RunError("docker_missing", "the docker command is not installed") from None


def kill(proc: subprocess.Popen) -> None:
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        proc.wait(timeout=30)


@contextlib.contextmanager
def bounded(proc: subprocess.Popen, seconds: float, reason: str, what: str):
    """Kill `proc` when the block (or the process) runs past `seconds`; a broken
    stream or the deadline is RunError `reason`, with the process killed."""
    fired = threading.Event()

    def stop() -> None:
        fired.set()
        kill(proc)

    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    try:
        yield
    except RunError:
        kill(proc)
        raise
    except STREAM_ERRORS as exc:
        kill(proc)
        if fired.is_set():
            raise RunError(reason, f"{what} did not finish within {int(seconds)} s") from None
        if getattr(exc, "errno", None) == errno.ENOSPC:
            raise RunError(*NO_DISK) from None
        raise RunError(reason, f"{what} broke off ({type(exc).__name__})") from None
    except BaseException:
        kill(proc)
        raise
    finally:
        timer.cancel()
    if fired.is_set():
        raise RunError(reason, f"{what} did not finish within {int(seconds)} s")


def wait(proc: subprocess.Popen, seconds: float) -> int:
    """The exit code; a process still running after `seconds` is killed (-9)."""
    try:
        return proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        kill(proc)
        return -9


def pipe_in(
    cmd: list[str], source, fh, log: Path, reason: str, seconds: float, what: str = "psql"
) -> None:
    """Copy `source` into the stdin of `cmd`, within `seconds`; its output goes to the log.

    psql's own refusal of a meta-command (restricted mode, dumpguard.py) is
    `dump_meta_command`; any other failure is `reason`, with the log's last line."""
    fh.flush()
    proc = popen(cmd, stdin=subprocess.PIPE, stdout=fh, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + seconds
    with bounded(proc, seconds, reason, what):
        try:
            with contextlib.suppress(BrokenPipeError):
                shutil.copyfileobj(source, proc.stdin, CHUNK)
        finally:
            with contextlib.suppress(BrokenPipeError):
                proc.stdin.close()
        rc = wait(proc, max(1.0, deadline - time.monotonic()))
    if rc != 0:
        fh.flush()
        last = last_line("\n".join(tail(log, 20)))
        if RESTRICTED in last:
            raise RunError(
                "dump_meta_command",
                "dump.sql holds a psql command, which a backup made by Odoo or pg_dump "
                "never does; psql refused it and the restore stopped",
            )
        raise RunError(reason, f"{what} stopped: {redact(last)}")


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
            if any(p in ("", ".", "..") for p in member.name.split("/")):
                raise RunError("pack_failed", "the filestore has a path that leaves it")
            if not member.isfile() or "/" not in member.name:
                continue
            rel = member.name.split("/", 1)[1]
            src = tar.extractfile(member)
            with zf.open(f"filestore/{rel}", "w", force_zip64=True) as out:
                shutil.copyfileobj(src, out, CHUNK)
            count += 1
    return count


def one_file_out(
    cmd: list[str], name: str, dest: Path, limit: int, seconds: float, refused: str
) -> None:
    """`docker cp <file> -`'s tar into `dest`: exactly one regular file, called `name`, of at
    most `limit` bytes. Code of a customer's app ran where the file comes from, and a link
    there could point to any file here: anything else is `refused` and nothing is written.
    A copy that breaks off is `docker_failed`."""
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.unlink(missing_ok=True)
    proc = popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + seconds
    try:
        with bounded(proc, seconds, "docker_failed", name):
            found = False
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                for member in tar:
                    if found or member.type != tarfile.REGTYPE or member.name != name:
                        raise RunError(refused, f"{name} is not one regular file")
                    if member.size > limit:
                        raise RunError(refused, f"{name} is larger than {limit} bytes")
                    found = True
                    with tmp.open("xb") as out:
                        shutil.copyfileobj(tar.extractfile(member), out, CHUNK)
            rc = wait(proc, max(1.0, deadline - time.monotonic()))
        if rc != 0 or not found:
            raise RunError("docker_failed", f"{name} could not be copied out")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def dump_into(cmd: list[str], zf: zipfile.ZipFile, name: str, fh, seconds: float) -> int:
    """Write the stdout of `cmd` into the zip as `name`, within `seconds`; the exit code."""
    proc = popen(cmd, stdout=subprocess.PIPE, stderr=fh)
    deadline = time.monotonic() + seconds
    with bounded(proc, seconds, "pack_failed", name):
        with zf.open(name, "w", force_zip64=True) as out:
            shutil.copyfileobj(proc.stdout, out, CHUNK)
        return wait(proc, max(1.0, deadline - time.monotonic()))
