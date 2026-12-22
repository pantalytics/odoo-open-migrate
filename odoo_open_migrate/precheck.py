"""The check after upload: dump.sql through the restore's filter, before anything runs.

The restore streams dump.sql through `runner.dumpguard.GuardedDump` into psql
(three layers, dumpguard.py). This runs the same filter over the same bytes
as a dry run, with no psql and no container: what the filter would refuse
during the first hop (`dump_meta_command`, `dump_bad_copy`,
`extension_not_allowed`, `dump_unreadable`) is refused at upload instead,
with the same words. The filter's output is thrown away.

It is an extra gate in front of the isolation, not instead of it: the
restore still runs the filter, psql's restricted mode and a non-superuser
owner. Streaming and bounded: the filter's own line cap (`MAX_LINE`), the
zip-bomb bounds `backup.read` already checked, and `MAX_SECONDS`.

The outcome goes on the job as `report.check`; start refuses a job without
`{"ok": true}` there (`check_not_passed`).
"""

import secrets
import time
import zipfile

from .backup import _ZIP_ERRORS
from .backup_dump import MAX_SCAN_SECONDS
from .job import PipelineError, now
from .runner import RunError, dumpguard

MAX_SECONDS = MAX_SCAN_SECONDS  # the same bound as reading the module table from the dump
CHUNK = dumpguard.CHUNK
NOT_PASSED = (
    "check_not_passed",
    "This backup has not passed the check after upload, so it cannot start. Upload it again.",
)


def scan(zip_path, clock=time.monotonic) -> None:
    """Read the zip's dump.sql through the filter to its end. Raises RunError when refused."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            _scan(zf, clock)
    except _ZIP_ERRORS as exc:
        raise RunError("dump_unreadable", f"dump.sql cannot be read from the zip ({exc})") from None


def _scan(zf, clock) -> None:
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
            if clock() > deadline:
                raise RunError(
                    "dump_unreadable",
                    f"checking dump.sql took longer than {MAX_SECONDS // 60} minutes",
                )


def passed() -> dict:
    return {"ok": True, "checked_at": now()}


def refused(exc: RunError) -> dict:
    return {"ok": False, "reason": exc.reason, "checked_at": now()}


def require(report: dict) -> None:
    """`check_not_passed` unless the job's check passed."""
    check = report.get("check")
    if not (isinstance(check, dict) and check.get("ok") is True):
        raise PipelineError(*NOT_PASSED)
