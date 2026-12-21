"""The run in the background: restore, then per hop a snapshot and the hop.

`Pipeline` mixes this in. One run at a time per worker (`_run_lock`). When a
hop fails, the agent's proposal runs on the same thread once the run lock
is released, so a slow AI never holds up the next job's run.

A run ends in one of four ways:

- `done`: the checks ran, the zip is packed, the job's containers are gone.
- `needs_fix`: the job keeps its containers and snapshots for the rerun.
- `gave_up`: the tries are spent; the containers are removed.
- `failed`: a step broke. The containers are removed, except when the reason
  is one a retry can cure (`RETRYABLE`) and a hop already passed: then the
  snapshots stay so `retry` can go on from the last one.

A job may run 8 hours of wall clock in all (docs/plan.md section 4); time
spent waiting for a person in `needs_fix` does not count. Past it the run
stops with `too_long`, checked before and after every hop.
"""

import threading
import time
from pathlib import Path

from . import compare as compare_mod
from . import oca as oca_mod
from .job import MAX_FIXES_PER_HOP, Error, Job
from .runner import RunError
from .stops import hop_words, summary

LOG_LINES = 40
MAX_RUN_SECONDS = 8 * 3600
RETRYABLE = frozenset(
    {
        "oca_fetch_failed",
        "openupgrade_fetch_failed",
        "image_pull_failed",
        "docker_failed",
        "worker_restarted",
        "snapshot_failed",
        "restore_failed",
    }
)
TOO_LONG = "The upgrade ran longer than 8 hours, the most one job may take."
KEEP_STATES = ("running", "needs_fix")  # the states whose containers a sweep leaves alone


class RunSteps:
    """Mixed into `Pipeline`; uses its `store`, `runner`, `agent`, `clock` and `lock`."""

    _threads: dict[str, threading.Thread]
    _run_lock: threading.Lock

    def _spawn(self, job_id: str, start_at: int, *, restore: bool = False) -> None:
        thread = threading.Thread(
            target=self._run, args=(job_id, start_at, restore), daemon=True, name=f"job-{job_id}"
        )
        self._threads[job_id] = thread
        thread.start()

    def wait(self, job_id: str, timeout: float = 30.0) -> Job:
        """Wait for the job's thread, its AI proposal included (tests, the command line)."""
        thread = self._threads.get(job_id)
        if thread:
            thread.join(timeout)
        return self.store.get(job_id)

    def _set(self, job_id: str, **changes) -> Job:
        with self.lock(job_id):
            job = self.store.get(job_id)
            for key, value in changes.items():
                setattr(job, key, value)
            return self.store.save(job)

    # -- cleaning up -------------------------------------------------------------

    def _cleanup(self, job_id: str) -> None:
        """Remove the job's databases and containers. A runner that cannot is noted."""
        try:
            self.runner.cleanup(self.job_dir(job_id))
        except RunError as exc:
            with self.lock(job_id):
                job = self.store.get(job_id)
                job.report["cleanup"] = {"reason": exc.reason, "detail": exc.detail}
                self.store.save(job)

    def _sweep(self) -> None:
        """At startup: remove what jobs that are not running or paused left behind."""
        for job in self.store.all():
            if job.state in KEEP_STATES:
                continue
            if job.report.pop("snapshots_kept", None) is not None:
                self.store.save(job)
            self._cleanup(job.id)

    def _fail(self, job_id: str, reason: str, detail: str) -> None:
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.state = "failed"
            job.error = Error(reason, detail, job.hop)
            keep = reason in RETRYABLE and bool(job.done_hops)
            if keep:
                job.report["snapshots_kept"] = True
            self.store.save(job)
        if not keep:
            self._cleanup(job_id)

    # -- the run -----------------------------------------------------------------

    def _run(self, job_id: str, start_at: int, restore: bool) -> None:
        propose = False
        with self._run_lock:
            started = self.clock()
            try:
                used = float(self.store.get(job_id).report.get("run_seconds", 0.0))
                propose = self._run_hops(
                    job_id, start_at, restore, started + MAX_RUN_SECONDS - used
                )
            except RunError as exc:
                self._fail(job_id, exc.reason, exc.detail)
            except Exception as exc:  # the thread must never leave a job running
                self._fail(
                    job_id,
                    "worker_error",
                    f"The worker stopped unexpectedly: {type(exc).__name__}.",
                )
            finally:
                self._spent(job_id, self.clock() - started)
        if propose:
            self._propose(job_id)

    def _spent(self, job_id: str, seconds: float) -> None:
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.report["run_seconds"] = round(job.report.get("run_seconds", 0.0) + seconds, 1)
            self.store.save(job)

    def _in_time(self, deadline: float) -> None:
        if self.clock() > deadline:
            raise RunError("too_long", TOO_LONG)

    def _addons(self, job: Job) -> list[Path]:
        """The code folder of every app that has its code. A found app without one stops."""
        code = self.job_dir(job.id) / "code"
        paths = []
        for app in job.apps:
            if app.state != "found":
                continue
            if not (code / app.module / app.module).is_dir():
                raise RunError(
                    "code_missing",
                    f"The code of {app.module} is not on the worker. Add it again.",
                )
            paths.append(code / app.module)
        return paths

    def _fetch_oca(self, job_id: str) -> None:
        """Fetch each OCA app's release from PyPI before the restore (oca.py).

        On the first run only: a rerun from a snapshot keeps the code it had.
        """
        job = self.store.get(job_id)
        for app in job.apps:
            if app.kind != "oca" or app.state != "found":
                continue
            try:
                oca_mod.fetch(self.job_dir(job_id), app, job.target)
            except oca_mod.FetchFailed as exc:
                raise RunError(exc.reason, exc.detail) from None

    def _run_hops(self, job_id: str, start_at: int, restore: bool, deadline: float) -> bool:
        """Run from hop `start_at`; True when a hop failed and the AI should look."""
        job_dir = self.job_dir(job_id)
        if restore:
            self._fetch_oca(job_id)
            self.runner.restore(job_dir, job_dir / "backup.zip")
        else:
            self.runner.rollback(job_dir, start_at)
        job = self.store.get(job_id)
        for n in range(start_at, len(job.hops)):
            self._in_time(deadline)
            label = job.hops[n]
            job = self._set(job_id, hop=label, state="running")
            if restore or n > start_at:
                self.runner.snapshot(job_dir, n)
            recipe = self.store.recipe(job_id)
            result = self.runner.hop(
                job_dir,
                tuple(label.split(" to ")),
                recipe.for_hop(label, "pre"),
                recipe.for_hop(label, "post"),
                self._addons(job),
                job.mode == "test",
            )
            with self.lock(job_id):
                job = self.store.get(job_id)
                runs = job.report.setdefault("hops", [])
                runs.append(
                    {"hop": label, "ok": result.ok, "seconds": round(result.seconds, 1),
                     "log": str(result.log)}
                )  # fmt: skip
                if result.ok:
                    job.done_hops = [*job.done_hops, label]
                self.store.save(job)
            self._in_time(deadline)
            if not result.ok:
                return self._paused(job_id, label, result.error_tail)
        self._finish(job_id)
        return False

    def _paused(self, job_id: str, label: str, tail: str) -> bool:
        """The hop failed: needs_fix (True: the AI should look) or gave_up."""
        with self.lock(job_id):
            job = self.store.get(job_id)
            tail = "\n".join(tail.splitlines()[-LOG_LINES:])
            tries = job.tries.get(label, 0)
            gave_up = tries >= MAX_FIXES_PER_HOP
            if gave_up:
                job.state = "gave_up"
                job.error = Error(
                    "gave_up",
                    f"{hop_words(label)} still fails after {tries} fixes. "
                    "A person needs to take a look.",
                    label,
                    tail,
                )
            else:
                job.state = "needs_fix"
                job.error = Error(
                    "hop_failed", summary(tail) or f"{hop_words(label)} stopped.", label, tail
                )
                if self.agent is not None:
                    self._agent_state(job, busy=True)
            self.store.save(job)
        if gave_up:
            self._cleanup(job_id)
            return False
        return self.agent is not None

    def _finish(self, job_id: str) -> None:
        job = self._set(job_id, hop="")
        job_dir = self.job_dir(job_id)
        logs = [Path(h["log"]) for h in job.report.get("hops", []) if h["ok"]]
        checks = compare_mod.quality(self.runner, job_dir, logs)
        self.runner.pack(job_dir, job_dir / "result.zip", job.target)
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.report["checks"] = checks
            job.state = "done"
            self.store.save(job)
        self._cleanup(job_id)


def wall_clock() -> float:
    return time.time()
