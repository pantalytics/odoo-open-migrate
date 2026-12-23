"""Jobs go 7 days after they were last touched, so the worker's disk does not fill.

A job is touched when it is made and on every save (a state change, a fix, a
chat line). `KEEP_DAYS` after that it is removed exactly as `delete` removes
it: the folder (backup zip, result zip, an app's zip on its way in), its
containers and volumes. A job running or being checked right now is left for
the next round. The sweep runs at startup (`_sweep`) and then every hour on
one background thread of the server (`start_expiry`).
"""

import logging
import threading
from datetime import datetime, timedelta

from .checksteps import checking
from .job import Job, NoJob, PipelineError

KEEP_DAYS = 7
EVERY_SECONDS = 3600
BUSY = ("running",)

log = logging.getLogger(__name__)


def touched(job: Job) -> datetime:
    return datetime.fromisoformat(job.updated_at or job.created_at)


def delete_at(job: Job) -> str:
    """When the job goes, ISO time (the same form as `updated_at`)."""
    return (touched(job) + timedelta(days=KEEP_DAYS)).isoformat()


def _busy(job: Job) -> bool:
    return job.state in BUSY or checking(job)


class ExpirySteps:
    """Mixed into `Pipeline`; uses its `store`, `clock`, `lock` and `_remove`."""

    def expire(self) -> list[str]:
        """Remove every job past `KEEP_DAYS`; the ids removed."""
        self.store.flush()
        gone = []
        for job in self.store.all():
            if self._expire_one(job.id):
                gone.append(job.id)
        return gone

    def _age_days(self, job: Job) -> float:
        return (self.clock() - touched(job).timestamp()) / 86400

    def _expire_one(self, job_id: str) -> bool:
        with self.lock(job_id):
            try:
                job = self.store.get(job_id)
            except NoJob:
                return False
            age = self._age_days(job)
            if age < KEEP_DAYS:
                return False
            if _busy(job) or self._agent_busy(job):
                log.info("expiry: job %s is %.1f days old but busy; next round", job_id, age)
                return False
            try:
                self._remove(job_id)
            except PipelineError as exc:
                log.warning("expiry: job %s not removed: %s", job_id, exc.reason)
                return False
        with self._locks_guard:
            self._locks.pop(job_id, None)
        log.info("expiry: job %s removed, reason expired, %.1f days old", job_id, age)
        return True

    def start_expiry(self, every: float = EVERY_SECONDS) -> threading.Event:
        """One daemon thread that expires jobs every `every` seconds; set the event to stop."""
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(every):
                try:
                    self.expire()
                except Exception:  # one bad round must not end the thread
                    log.exception("expiry: the round failed")

        threading.Thread(target=loop, name="expiry", daemon=True).start()
        return stop
