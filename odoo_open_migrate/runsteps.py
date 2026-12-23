"""The run in the background: restore, then per hop a snapshot and the hop.

`Pipeline` mixes this in. One run at a time per worker (`_run_lock`). When a
hop fails, the agent's proposal runs on the same thread once the run lock
is released, so a slow AI never holds up the next job's run.

A run ends in one of four ways:

- `done`: the checks ran, the zip is packed, the job's containers are gone.
- `needs_fix`: the job keeps its containers and snapshots for the rerun.
- `gave_up`: the tries are spent; the containers are removed.
- `failed`: a step broke. The containers are removed, except when the reason
  is one a retry can cure (`RETRYABLE`), a hop already passed and the step
  that broke was a snapshot, a hop or the finish: then the snapshots stay
  and `report.snapshots_kept` says how `retry` goes on (`RESUME`). A broken
  rollback keeps nothing; its retry is a fresh start.

A job may run 8 hours of wall clock in all (docs/plan.md section 4); time
spent waiting for a person in `needs_fix` does not count. Past it the run
stops with `too_long`, checked before and after every hop.
"""

import hashlib
import logging
import threading
import time
import traceback
from pathlib import Path

from . import compare as compare_mod
from . import deviations
from . import oca as oca_mod
from . import themes as themes_mod
from .agentsteps import ai_working
from .community import steps
from .job import MAX_FIXES_PER_HOP, Error, Job, PipelineError
from .runner import RunError
from .stops import hop_words, summary

LOG_LINES = 40
MAX_RUN_SECONDS = 8 * 3600
RETRYABLE = frozenset(
    {
        "oca_fetch_failed",
        "openupgrade_fetch_failed",
        "open_app_fetch_failed",
        "image_pull_failed",
        "docker_failed",
        "container_killed",
        "no_disk",
        "worker_restarted",
        "snapshot_failed",
        "restore_failed",
        "check_timed_out",  # the check after upload (checksteps.py): checked again
    }
)
# How a retry goes on, by the step that broke: take the snapshot the run could not
# take (the work database is as the last hop left it), go back to the snapshot of
# the hop that broke, or only check and pack again (every hop passed).
RESUME = {"snapshot": "snapshot", "hop": "rollback", "finish": "finish"}
TOO_LONG = "The upgrade ran longer than 8 hours, the most one job may take."
KEEP_STATES = ("running", "needs_fix")  # the states whose containers a sweep leaves alone

log = logging.getLogger(__name__)


class RunSteps:
    """Mixed into `Pipeline`; uses its `store`, `runner`, `agent`, `clock` and `lock`."""

    _threads: dict[str, threading.Thread]
    _run_lock: threading.Lock

    def _spawn(self, job_id: str, start_at: int, how: str) -> None:
        """Run from hop `start_at`. `how`: restore, rollback, snapshot or finish."""
        thread = threading.Thread(
            target=self._run, args=(job_id, start_at, how), daemon=True, name=f"job-{job_id}"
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
        """At startup: jobs past their days go (`expiry.py`), then what jobs that are not
        running or paused left behind."""
        self.expire()
        for job in self.store.all():
            if job.state in KEEP_STATES:
                continue
            if job.report.pop("snapshots_kept", None) is not None:
                self.store.save(job)
            self._cleanup(job.id)

    def _fail(self, job_id: str, reason: str, detail: str, step: str = "") -> None:
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.state = "failed"
            job.error = Error(reason, detail, job.hop)
            keep = reason in RETRYABLE and bool(job.done_hops) and step in RESUME
            if keep:
                job.report["snapshots_kept"] = RESUME[step]
            self.store.save(job)
        if not keep:
            self._cleanup(job_id)

    def retry(self, job_id: str) -> Job:
        """A run that failed for a reason a retry can cure: on from where it broke when the
        snapshots were kept (`RESUME`), else back to `ready` for a fresh start.

        A paused job (`needs_fix`) runs its hop again from its snapshot with the fixes it has:
        what stopped it can have been passing, or a fault of ours that is mended by now. No
        try is counted, and a proposal keeps waiting for its yes."""
        with self.lock(job_id):
            job = self._job(job_id, "failed", "needs_fix")
            if ai_working(job):
                raise PipelineError("ai_busy", "The AI is still answering. Try again in a moment.")
            paused = job.state == "needs_fix"
            reason = job.error.reason if job.error else ""
            if not paused and reason not in RETRYABLE:
                raise PipelineError(
                    "not_retryable", "This failure does not go away by trying again."
                )
            if reason == "check_timed_out":
                self._check_again(job)
                self.store.save(job)
                self._spawn_check(job_id)
                return job
            how = RESUME["hop"] if paused else job.report.pop("snapshots_kept", None)
            kept = paused or (how in RESUME.values() and bool(job.done_hops))
            if paused:
                self._agent_state(job, busy=False)
            job.error = None
            n = len(job.done_hops)
            if kept:
                job.state, job.hop = "running", job.hops[n] if n < len(job.hops) else ""
            else:
                job.state, job.hop, job.done_hops = "ready", "", []
            self.store.save(job)
        if kept:
            self._spawn(job_id, n, how)
        return job

    # -- the run -----------------------------------------------------------------

    def _run(self, job_id: str, start_at: int, how: str) -> None:
        propose = False
        at = {"step": how}  # the step running now, for `_fail`
        with self._run_lock:
            started = self.clock()
            try:
                used = float(self.store.get(job_id).report.get("run_seconds", 0.0))
                deadline = started + MAX_RUN_SECONDS - used
                propose = self._run_hops(job_id, start_at, how, deadline, at)
            except RunError as exc:
                self._fail(job_id, exc.reason, exc.detail, at["step"])
            except Exception as exc:  # the thread must never leave a job running
                at_code = traceback.extract_tb(exc.__traceback__)[-1]
                # Where, never the message: it can hold a value from the backup.
                log.error(
                    "job %s: %s at %s:%s",
                    *(job_id, type(exc).__name__, Path(at_code.filename).name, at_code.lineno),
                )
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
        """The code folder of every app that has its code. A found app without one stops.

        For the last hop only: the code is for the target version, and Odoo 18 refuses to
        load a module that says 19.0. On the hops before, its app waits as `to upgrade`.
        """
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

    def _fetch_apps(self, job_id: str) -> None:
        """Fetch each OCA app's release from PyPI (oca.py) and Odoo's own themes (themes.py)
        before the restore.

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
        found = [a for a in job.apps if a.kind == "theme" and a.state == "found"]
        try:
            themes_mod.fetch(self.job_dir(job_id), found)
        except themes_mod.FetchFailed as exc:
            raise RunError(exc.reason, exc.detail) from None

    def _run_hops(self, job_id: str, start_at: int, how: str, deadline: float, at: dict) -> bool:
        """Run from hop `start_at`; True when a hop failed and the AI should look.

        `how` the run begins: restore the backup, roll back to snapshot `start_at`,
        take snapshot `start_at` from the work database as it is, or only finish.
        `at["step"]` says which step runs now.
        """
        job_dir = self.job_dir(job_id)
        if how == "restore":
            self._fetch_apps(job_id)
            self.runner.restore(job_dir, job_dir / "backup.zip")
        elif how == "rollback":
            self.runner.rollback(job_dir, start_at)
        job = self.store.get(job_id)
        for n in range(start_at, len(job.hops)):
            self._in_time(deadline)
            label = job.hops[n]
            job = self._set(job_id, hop=label, state="running")
            if how in ("restore", "snapshot") or n > start_at:
                at["step"] = "snapshot"
                self.runner.snapshot(job_dir, n)
            at["step"] = "hop"
            recipe, addons = self.store.recipe(job_id), self._addons(job)
            if label in steps.ALL:
                result = self._community_step(job, label, recipe, addons)
            else:
                result = self.runner.hop(
                    job_dir,
                    tuple(label.split(" to ")),
                    recipe.for_hop(label, "pre"),
                    recipe.for_hop(label, "post"),
                    addons if label == steps.versions(job.hops)[-1] else [],
                    job.mode == "test",
                )
            with self.lock(job_id):
                job = self.store.get(job_id)
                runs = job.report.setdefault("hops", [])
                runs.append(
                    {"hop": label, "ok": result.ok, "seconds": round(result.seconds, 1),
                     "log": str(result.log),
                     "own_steps": [s for s in deviations.names(label)
                                   if s not in recipe.skipped(label)]}
                )  # fmt: skip
                if result.ok:
                    job.done_hops = [*job.done_hops, label]
                self.store.save(job)
            self._in_time(deadline)
            if not result.ok:
                return self._paused(job_id, label, result.error_tail)
        at["step"] = "finish"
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
        checks = compare_mod.quality(self.runner, job_dir, logs, self.enterprise_modules(job))
        # Crons and mail servers were off for the whole run; a production result gets back
        # what was on in the backup, a test result stays neutralized.
        test = job.mode == "test"
        back_on = None if test else self.runner.reactivate(job_dir)
        result = job_dir / "result.zip"
        self.runner.pack(job_dir, result, job.target)
        with result.open("rb") as fh:
            packed = {
                "size": result.stat().st_size,
                "sha256": hashlib.file_digest(fh, "sha256").hexdigest(),
            }
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.report["checks"] = checks
            job.report["result"] = packed
            job.report["schedules"] = {
                "off_during_run": True,
                "in_result": "off" if test else "as_in_backup",
                "switched_back_on": back_on,
            }
            self._community_done(job)
            job.state = "done"
            self.store.save(job)
        self._cleanup(job_id)


def wall_clock() -> float:
    return time.time()
