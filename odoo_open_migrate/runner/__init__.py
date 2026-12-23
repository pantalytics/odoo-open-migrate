"""Where the hops run. The pipeline talks to a `Runner` and nothing else.

`docker.py` runs Odoo's official images with OpenUpgrade in Docker on the
worker. `fake.py` pretends, for tests and for the tool's screens.

Databases: `ref` is the backup as restored, never touched again (the
reference for the quality checks). `work` is the copy that is upgraded.
Before each hop the runner snapshots `work` as `snap_<n>`, so a hop can be
run again from where it started.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..recipe import Fix


@dataclass
class HopResult:
    ok: bool
    seconds: float
    log: Path  # the full log, on the job's disk
    error_tail: str = ""  # the last error lines, redacted, when not ok


class Runner(Protocol):
    def restore(self, job_dir: Path, backup_zip: Path) -> None:
        """Load the zip into `ref` and `work`, the filestore beside them. Raises RunError."""

    def snapshot(self, job_dir: Path, n: int) -> None:
        """Copy `work` (database and filestore) to snapshot n."""

    def rollback(self, job_dir: Path, n: int) -> None:
        """Put snapshot n back as `work`."""

    def hop(
        self,
        job_dir: Path,
        hop: tuple[str, str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
    ) -> HopResult:
        """Run one hop on `work`: pre fixes, OpenUpgrade, post fixes."""

    def strip(
        self,
        job_dir: Path,
        source: str,
        modules: list[str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
    ) -> HopResult:
        """Take Enterprise's `modules` off `work`, on the series the backup is on."""

    def open_apps(
        self,
        job_dir: Path,
        target: str,
        install: list[str],
        repos: list[str],
        loads: list[str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
        update: bool,
    ) -> HopResult:
        """Install the open apps on `work` and put Enterprise's data in them."""

    def same_version(
        self,
        job_dir: Path,
        target: str,
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
    ) -> HopResult:
        """Load `work`, on `target` already, and update the apps in `addons`."""

    def settled(self, job_dir: Path) -> dict:
        """What the open apps step installed and what did not come along."""

    def query(
        self, job_dir: Path, db: str, sql: str, limit: int = 50, timeout_ms: int = 60_000,
        max_bytes: int = 32 << 20,
    ) -> list[dict]:  # fmt: skip
        """Read-only SQL on `ref` or `work`, at most `limit` rows, within `timeout_ms`, its
        answer at most `max_bytes` (`query_too_big`).

        The 60 s default is for the agent and the MCP; the quality checks pass
        their own. Past it: RunError `query_timeout`."""

    def screens(self, job_dir: Path, target: str, addons: list[Path], gone: dict) -> dict:
        """Open everything in `work` with the target's Odoo; what does not open, or names a
        field that is gone (`gone`: model to fields). A view of the customer's own that does
        not fit is adjusted or switched off. RunError `query_failed` when it cannot look."""

    def copies(
        self, job_dir: Path, live_zip: Path, test_zip: Path, version: str, addons: list[Path]
    ) -> dict:
        """Write `work` twice as an Odoo backup zip for `version`: as it was at the customer
        (what the restore switched off is on again), and as a test copy that sends nothing.
        `{"starts": {kind: how many start by themselves in the first}, "was_test_copy": bool}`"""

    def pack(self, job_dir: Path, out_zip: Path, version: str) -> None:
        """Write `work` as an Odoo backup zip for `version`."""

    def cleanup(self, job_dir: Path) -> None:
        """Drop every database and container of this job."""


class RunError(Exception):
    """A step of the runner failed. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
