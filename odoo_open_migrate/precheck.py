"""The check after upload: dump.sql through the restore's filter, before anything runs.

The restore streams dump.sql through `runner.dumpguard.GuardedDump` into psql
(three layers, dumpguard.py). This runs the same filter over the same bytes
as a dry run, with no psql and no container: what the filter would refuse
during the first hop (`dump_meta_command`, `dump_bad_copy`,
`extension_not_allowed`, `dump_unreadable`) is refused before anything acts
on the backup, with the same words. The filter's output is thrown away.

It is an extra gate in front of the isolation, not instead of it: the
restore still runs the filter, psql's restricted mode and a non-superuser
owner. Streaming and bounded: the filter's own line cap (`MAX_LINE`), the
zip-bomb bounds `backup.read` already checked, and `MAX_SECONDS`, the
restore's own bound, so a dump that restores in time also checks in time.

It runs in the background (checksteps.py); the outcome goes on the job as
`report.check`, and start refuses a job without `{"ok": true}` there.
"""

import secrets
import time
import zipfile

from .backup import _ZIP_ERRORS
from .job import now
from .runner import RunError, dumpguard

# The restore's bound (runner/docker.py, RESTORE_TIMEOUT): the restore reads the same
# bytes through the same filter and psql besides, so the dry run alone is never slower.
MAX_SECONDS = 8 * 3600
CHUNK = dumpguard.CHUNK
TIMED_OUT = "check_timed_out"
CANCELLED = "check_cancelled"  # the job was removed while it was checked
BROKE = "dump.sql could not be checked"
NOT_PASSED = (
    "check_not_passed",
    "This backup did not pass the check after upload, so it cannot start. Upload it again.",
)
CHECKING = (
    "checking",
    "We are still checking this backup. You can start it once the check is done.",
)


def scan(zip_path, clock=time.monotonic, stop=lambda: False) -> None:
    """Read the zip's dump.sql through the filter to its end. Raises RunError when refused.

    `stop` is asked between reads; True ends the check as `check_cancelled`."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            _scan(zf, clock, stop)
    except _ZIP_ERRORS as exc:
        raise RunError("dump_unreadable", f"dump.sql cannot be read from the zip ({exc})") from None


def _scan(zf, clock, stop) -> None:
    with zf.open("dump.sql") as head:
        if head.read(5) == b"PGDMP":
            raise RunError(
                "dump_custom_format",
                "dump.sql is in pg_dump's custom format, not plain SQL",
            )
    with zf.open("dump.sql") as head:
        made = dumpguard.wanted(head)
    deadline = clock() + MAX_SECONDS
    with zf.open("dump.sql") as dump:
        guard = dumpguard.GuardedDump(dump, secrets.token_hex(16), made)
        while guard.read(CHUNK):
            if stop():
                raise RunError(CANCELLED, "the job was removed")
            if clock() > deadline:
                raise RunError(
                    TIMED_OUT,
                    f"Checking dump.sql took longer than {MAX_SECONDS // 3600} hours. "
                    "Try again when the worker is less busy.",
                )


def busy() -> dict:
    return {"ok": None, "busy": True, "started_at": now()}


def passed() -> dict:
    return {"ok": True, "checked_at": now()}


def refused(exc: RunError) -> dict:
    return {"ok": False, "reason": exc.reason, "checked_at": now()}
