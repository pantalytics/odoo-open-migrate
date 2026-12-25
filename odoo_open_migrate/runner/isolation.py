"""How far a job container can reach: its capabilities, its runtime, its log.

The backup is the customer's, and so whatever its dump and filestore hold
(docs/spikes/restore_isolation.md). Every container a job starts:

- drops every Linux capability and adds back only what its image needs to
  start, measured 2026-12-21 (`--cap-drop ALL`):
  PostgreSQL (`postgres:16`) needs CHOWN, SETUID and SETGID for its
  entrypoint to hand the data folder to the postgres user and step down to
  it, FOWNER for its chmod of that folder and of /run/postgresql, and
  DAC_OVERRIDE for the copies run in it as root (`docker exec`, the
  filestore snapshots). Odoo (`odoo:19.0`, as the image's odoo user) needs
  none. The chown that hands work's filestore to Odoo runs as root in the
  Odoo image with CHOWN, DAC_OVERRIDE and FOWNER only;
- has `--security-opt no-new-privileges` (no setuid gains);
- runs under `OOM_JOB_RUNTIME` when set, `runsc` (gVisor) in production: a
  kernel in user space, so even root in the container does not talk to the
  host's kernel. Start-up refuses a runtime the daemon does not list
  (`runtime_missing`).

What Odoo prints is capped per run (`MAX_LOG_BYTES`): past it the middle
is left out and the last `TAIL_BYTES` are kept, so the error at the end of
a failed step is still there.
"""

import contextlib
import json
import os
import re
import subprocess
import threading
from collections import deque

from . import RunError

DB_CAPS = ("CHOWN", "SETUID", "SETGID", "FOWNER", "DAC_OVERRIDE")
ODOO_CAPS: tuple[str, ...] = ()
CHOWN_CAPS = ("CHOWN", "DAC_OVERRIDE", "FOWNER")
RUNTIME = re.compile(r"^[a-z0-9_-]+$")
MAX_LOG_BYTES = 256 * 1024**2
TAIL_BYTES = 4 * 1024**2
BLOCK = 1 << 16


def flags(caps: tuple[str, ...], runtime: str = "") -> list[str]:
    """`docker run` flags: no capability but `caps`, no setuid gains, the runtime when set."""
    out = ["--cap-drop", "ALL"]
    for cap in caps:
        out += ["--cap-add", cap]
    out += ["--security-opt", "no-new-privileges"]
    if runtime:
        out += ["--runtime", runtime]
    return out


def check_runtime_name(value: str) -> str:
    value = value.strip()
    if value and not RUNTIME.match(value):
        raise RunError(
            "bad_job_runtime", f"OOM_JOB_RUNTIME must be a runtime's name, not {value!r}"
        )
    return value


def runtimes_listed(info_json: str) -> set[str]:
    """The names in `docker info --format '{{json .Runtimes}}'`."""
    try:
        data = json.loads(info_json or "{}")
    except json.JSONDecodeError:
        return set()
    return set(data) if isinstance(data, dict) else set()


def copy_capped(src, out, cap: int = MAX_LOG_BYTES, tail: int = TAIL_BYTES) -> int:
    """Copy the binary stream `src` into the binary file `out`: the first `cap` bytes,
    then only the last `tail`, with a line saying how much was left out. The bytes read.

    A log that cannot be written (a full disk) does not stop the reading: `src` is
    read to its end and the rest discarded, so the process writing it never blocks."""
    written, total = 0, 0
    kept: deque[bytes] = deque()
    kept_size = 0
    broken = False
    while block := src.read(BLOCK):
        total += len(block)
        if broken:
            continue
        if written < cap:
            head = block[: cap - written]
            try:
                out.write(head)
            except (OSError, ValueError):
                broken = True
                continue
            written += len(head)
            block = block[len(head) :]
        if block:
            kept.append(block)
            kept_size += len(block)
            while kept and kept_size - len(kept[0]) >= tail:
                kept_size -= len(kept.popleft())
    if broken:
        return total
    try:
        if kept:
            rest = b"".join(kept)[-tail:]
            left = total - written - len(rest)
            if left > 0:
                out.write(f"\n=== oom: {left} bytes of output left out here\n".encode())
            out.write(rest)
        out.flush()
    except (OSError, ValueError):
        pass
    return total


ERROR_BYTES = 1 << 16
QUERY_BYTES = 32 << 20  # the answer of one query of ours, a quality check's included
TOO_BIG = (
    "the answer is over {} KiB; ask for fewer columns, or for a part of a long one with left(...)"
)


def run_capped(
    args: list[str], fh, cap: int = MAX_LOG_BYTES, **kwargs
) -> subprocess.CompletedProcess:
    """`subprocess.run(args, stdout=<the log>)` with the log capped (`copy_capped`).

    `fh` is the log, open for writing; the child writes into a pipe a thread empties."""
    fh.flush()
    out = getattr(fh, "buffer", fh)
    read_fd, write_fd = os.pipe()
    reader = os.fdopen(read_fd, "rb")
    thread = threading.Thread(target=copy_capped, args=(reader, out, cap), daemon=True)
    thread.start()
    try:
        return subprocess.run(args, stdout=write_fd, stderr=subprocess.STDOUT, **kwargs)
    finally:
        os.close(write_fd)
        thread.join()
        with contextlib.suppress(OSError):
            reader.close()


def run_read(args: list[str], cap: int, **kwargs) -> subprocess.CompletedProcess:
    """`subprocess.run(args, capture_output=True)` that holds at most `cap` + 1 bytes of the
    output and `ERROR_BYTES` of the errors, as text; the rest is read and thrown away, so the
    child ends, and more than `cap` is `query_too_big`. One value of a query can be a gigabyte,
    and so can the error that quotes it."""
    held, threads, ends = [], [], []
    for most in (cap + 1, ERROR_BYTES):
        read_fd, write_fd = os.pipe()
        kept = bytearray()
        thread = threading.Thread(target=_hold, args=(read_fd, kept, most), daemon=True)
        thread.start()
        held.append(kept)
        threads.append(thread)
        ends.append(write_fd)
    try:
        proc = subprocess.run(args, stdout=ends[0], stderr=ends[1], text=True, **kwargs)
    finally:
        for fd in ends:
            os.close(fd)
        for thread in threads:
            thread.join()
    if len(held[0]) > cap:
        raise RunError("query_too_big", TOO_BIG.format(cap // 1024))
    out, err = (bytes(b).decode(errors="replace") for b in held)
    return subprocess.CompletedProcess(args, proc.returncode, out, err)


def _hold(fd: int, kept: bytearray, most: int) -> None:
    with os.fdopen(fd, "rb") as pipe:
        while chunk := pipe.read1(1 << 16):
            kept += chunk[: max(0, most - len(kept))]
