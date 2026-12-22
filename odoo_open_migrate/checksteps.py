"""The check after upload, in the background (precheck.py says what it reads).

The upload returns as soon as the zip is stored and read; the job carries
`report.check = {"ok": null, "busy": true}` while dump.sql goes through the
filter in a thread of its own, at most `MAX_CHECKS` at a time on a worker.
It ends `{"ok": true}`, or the job `failed` with the filter's reason and its
zip removed (`check_timed_out` keeps the zip: `retry` checks again).

A job from before the check has no `report.check`: its start begins the
check instead (`checking`), and a check a restart cut off begins again at
startup. Any exception the filter did not name ends the job `failed` with
`dump_unreadable`, logged with its type only.
"""

import logging
import threading

from . import precheck
from .job import Error, Job, NoJob, PipelineError
from .runner import RunError

MAX_CHECKS = 2
log = logging.getLogger(__name__)


def checking(job: Job) -> bool:
    check = job.report.get("check")
    return isinstance(check, dict) and bool(check.get("busy"))


class CheckSteps:
    """Pipeline's check steps (a mixin: the store, locks and `_check_slots` are Pipeline's)."""

    def _queue_check(self, job: Job) -> None:
        """Mark `job` as being checked; the caller saves it, then calls `_spawn_check`."""
        job.report["check"] = precheck.busy()

    def _spawn_check(self, job_id: str) -> None:
        thread = threading.Thread(
            target=self._check, args=(job_id,), daemon=True, name=f"check-{job_id}"
        )
        with self._locks_guard:
            self._checks[job_id] = thread
        thread.start()

    def wait_check(self, job_id: str, timeout: float = 30.0) -> Job:
        """For tests and the CLI: wait for the job's check thread."""
        with self._locks_guard:
            thread = self._checks.get(job_id)
        if thread is not None:
            thread.join(timeout)
        return self.store.get(job_id)

    def _check(self, job_id: str) -> None:
        try:
            failure = self._scan(job_id)
            if failure is None or failure.reason != precheck.CANCELLED:
                self._end_check(job_id, failure)
        finally:
            with self._locks_guard:
                self._checks.pop(job_id, None)

    def _scan(self, job_id: str) -> RunError | None:
        """The filter over the job's dump.sql: None, or why it was refused."""
        zip_path = self.job_dir(job_id) / "backup.zip"

        def gone() -> bool:
            return not zip_path.exists()

        try:
            with self._check_slots:
                if gone():
                    return RunError(precheck.CANCELLED, "the job was removed")
                precheck.scan(zip_path, stop=gone)
        except RunError as exc:
            return exc
        except Exception as exc:
            log.error("the check of job %s broke (%s)", job_id, type(exc).__name__)
            return RunError("dump_unreadable", precheck.BROKE)
        return None

    def _end_check(self, job_id: str, failure: RunError | None) -> None:
        try:
            with self.lock(job_id):
                try:
                    job = self.store.get(job_id)
                except NoJob:
                    return  # removed while it was checked
                if failure is None:
                    job.report["check"] = precheck.passed()
                else:
                    job.report["check"] = precheck.refused(failure)
                    job.state = "failed"
                    job.error = Error(failure.reason, failure.detail)
                    if failure.reason != precheck.TIMED_OUT:
                        (self.job_dir(job_id) / "backup.zip").unlink(missing_ok=True)
                self.store.save(job)
        except Exception as exc:  # the disk, say: logged, the job keeps its busy check
            log.error("the check of job %s was not saved (%s)", job_id, type(exc).__name__)

    def _require_check(self, job: Job) -> None:
        """Start's gate, under the job's lock: a passed check, else a refusal.

        A job without a check (made before it existed) begins one now."""
        check = job.report.get("check")
        if check is None and (self.job_dir(job.id) / "backup.zip").exists():
            self._queue_check(job)
            self.store.save(job)
            self._spawn_check(job.id)
            raise PipelineError(*precheck.CHECKING)
        if checking(job):
            raise PipelineError(*precheck.CHECKING)
        if not (isinstance(check, dict) and check.get("ok") is True):
            raise PipelineError(*precheck.NOT_PASSED)

    def _check_again(self, job: Job) -> None:
        """`retry` of a `check_timed_out`: back where it was, and checked again."""
        job.error = None
        if job.target:
            self._code_state(job)
        else:
            job.state = "uploaded"
        self._queue_check(job)

    def _resume_checks(self) -> None:
        """At startup: a check the restart cut off begins again."""
        for job in self.store.all():
            if checking(job) and (self.job_dir(job.id) / "backup.zip").exists():
                self._spawn_check(job.id)
