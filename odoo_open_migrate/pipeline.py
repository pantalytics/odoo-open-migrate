"""The orchestration: one job from an uploaded backup to an upgraded zip.

The tool's screens, the HTTP API and the MCP tools all call this and nothing
else (plan 3.5: one set of tools, two doors). A job moves through the states
in `job.py`; each call here checks the state it needs and refuses the rest
with a named reason.

The run itself (restore, then per hop a snapshot and the hop with the
recipe's approved fixes) happens in a background thread. One run at a time
per worker; every change to a job happens under that job's lock.
"""

import importlib
import re
import shutil
import threading
from pathlib import Path
from typing import BinaryIO

from . import backup as backup_mod
from . import hops as hops_mod
from .agentsteps import AgentSteps
from .job import MAX_FIXES_PER_HOP, Error, Job, JobStore, NoJob, PipelineError
from .recipe import BadFix, Fix
from .runner import RunError, Runner
from .stops import hop_words, odoo, refusal, summary

READ_ONLY = re.compile(r"^\s*(select|with|explain)\b", re.IGNORECASE)
LOG_LINES = 40
MAX_BACKUP_BYTES = 20 * 1024**3  # plan section 4: a zip up to 20 GiB, for both doors
CHUNK = 1 << 20
RESTARTED = "The worker restarted during the run. Start again."
TOO_BIG = "The backup is larger than 20 GiB, the most we take."


def _dep(name: str):
    """The engine modules other parts of v1 provide, imported when first used."""
    return importlib.import_module(f"odoo_open_migrate.{name}")


class Pipeline(AgentSteps):
    def __init__(self, store: JobStore, runner: Runner, agent=None):
        self.store = store
        self.runner = runner
        self.agent = agent  # None: no AI key, the person reads the error alone
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._run_lock = threading.Lock()  # one run per worker
        self._threads: dict[str, threading.Thread] = {}
        self._recover()

    def _recover(self) -> None:
        """A run's thread dies with the process: what it left running has failed."""
        for job in self.store.all():
            agent = job.report.get("agent")
            stale = isinstance(agent, dict) and agent.get("busy")
            if job.state != "running" and not stale:
                continue
            if job.state == "running":
                job.state = "failed"
                job.error = Error("worker_restarted", RESTARTED, job.hop)
            if stale:
                job.report["agent"] = {
                    "busy": False,
                    "reason": "worker_restarted",
                    "detail": "The worker restarted while the AI was looking. Ask it again.",
                }
            self.store.save(job)

    # -- helpers ---------------------------------------------------------

    def lock(self, job_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(job_id, threading.Lock())

    def _job(self, job_id: str, *states: str) -> Job:
        job = self.store.get(job_id)
        if states and job.state not in states:
            raise PipelineError(
                "wrong_state", f"the job is {job.state}, this needs {' or '.join(states)}"
            )
        return job

    def mine(self, job_id: str, owner: str) -> Job:
        """The job, if `owner` owns it. Someone else's job is `NoJob`, as if it were not there."""
        job = self.store.get(job_id)
        if job.owner != owner:
            raise NoJob(job_id)
        return job

    def job_dir(self, job_id: str) -> Path:
        return self.store.folder(job_id)

    def view(self, job_id: str) -> dict:
        """The job as the screens and tools see it: its state plus the open proposal."""
        job = self.store.get(job_id)
        data = job.to_dict()
        recipe = self.store.recipe(job_id)
        data["proposal"] = next(
            (f.__dict__ for f in reversed(recipe.pending()) if f.hop == job.hop), None
        )
        data["fixes"] = [f.__dict__ for f in recipe.fixes]
        data["ai"] = self.agent is not None
        major = re.search(r"(\d+)\.", job.source)
        open_ = job.state in ("uploaded", "needs_code", "ready") and major
        data["targets"] = [f"{t}.0" for t in hops_mod.targets(int(major[1]))] if open_ else []
        return data

    # -- 1. upload ---------------------------------------------------------

    def upload(self, filename: str, data: bytes | BinaryIO, owner: str = "local") -> Job:
        """Keep the zip and read it. A refused zip leaves no job folder behind."""
        job_id = self.store.new_id()
        folder = self.job_dir(job_id)
        folder.mkdir(parents=True)
        try:
            b = self._keep_zip(folder / "backup.zip", data)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        name = Path(filename or "backup.zip").name
        job = Job(
            id=job_id,
            filename=name,
            source=b.series,
            edition=b.edition,
            modules=len(b.modules),
            owner=owner,
        )
        stop = refusal(b)
        if stop:
            job.state = "failed"
            job.error = Error(*stop)
        return self.store.save(job)

    @staticmethod
    def _keep_zip(zip_path: Path, data: bytes | BinaryIO) -> "backup_mod.Backup":
        too_big = PipelineError("too_big", TOO_BIG, 413)
        if isinstance(data, bytes | bytearray):
            if len(data) > MAX_BACKUP_BYTES:
                raise too_big
            zip_path.write_bytes(data)
        else:
            written = 0
            with zip_path.open("wb") as out:
                while chunk := data.read(CHUNK):
                    written += len(chunk)
                    if written > MAX_BACKUP_BYTES:
                        raise too_big
                    out.write(chunk)
        try:
            return backup_mod.read(zip_path)
        except backup_mod.Refused as exc:
            raise PipelineError(exc.reason, exc.detail, 422) from None

    # -- 2. target -----------------------------------------------------------

    def set_target(self, job_id: str, target: str, edition: str | None = None) -> Job:
        with self.lock(job_id):
            job = self._job(job_id, "uploaded", "needs_code", "ready")
            major = int(job.source.split(".")[0])
            allowed = hops_mod.targets(major)
            try:
                want = int(str(target).split(".")[0])
            except ValueError:
                want = -1
            if want not in allowed:
                names = ", ".join(f"Odoo {t}" for t in allowed)
                raise PipelineError(
                    "target_unsupported", f"{odoo(job.source)} can go to {names}.", 422
                )
            if edition and edition != job.edition:
                raise PipelineError(
                    "edition_change_not_yet",
                    "Switching between Community and Enterprise is not available yet.",
                    422,
                )
            job.target = f"{want}.0"
            sorter = _dep("modules")
            try:
                job.hops = [hops_mod.label(h) for h in hops_mod.plan(major, want)]
                modules = backup_mod.read(self.job_dir(job_id) / "backup.zip").modules
                job.apps = sorter.sort_apps(modules, job.source, job.target)
                job.report["not_analysed"] = sorter.odoo_modules_not_analysed(
                    modules, job.source, job.target
                )
            except hops_mod.NoWay as exc:
                raise PipelineError(exc.reason, exc.detail, 422) from None
            except sorter.Unreachable as exc:
                raise PipelineError(exc.reason, exc.detail, 503) from None
            self._code_state(job)
            return self.store.save(job)

    @staticmethod
    def _code_state(job: Job) -> None:
        job.state = "needs_code" if any(a.state == "needs_code" for a in job.apps) else "ready"

    # -- 3. new code for apps --------------------------------------------------

    def add_code(
        self,
        job_id: str,
        module: str,
        *,
        zip_data: bytes | None = None,
        github: str | None = None,
        leave_out: bool = False,
    ) -> Job:
        given = sum([zip_data is not None, bool(github), bool(leave_out)])
        if given != 1:
            raise PipelineError(
                "one_source", "give one of: a zip, a GitHub URL, or leave the app out", 422
            )
        with self.lock(job_id):
            job = self._job(job_id, "needs_code", "ready")
            index = next((i for i, a in enumerate(job.apps) if a.module == module), None)
            if index is None:
                raise PipelineError("no_such_app", f"{module} is not an app of this job", 404)
            sources = _dep("sources")
            app = job.apps[index]
            try:
                if leave_out:
                    app = sources.leave_out(app)
                elif github:
                    app = sources.from_github(self.job_dir(job_id), app, github, job.target)
                else:
                    app = sources.from_zip(self.job_dir(job_id), app, zip_data, job.target)
            except sources.CodeRefused as exc:
                job.apps[index].detail = exc.detail
                self.store.save(job)
                raise PipelineError(exc.reason, exc.detail, 422) from None
            job.apps[index] = app
            self._code_state(job)
            return self.store.save(job)

    # -- 4. run ----------------------------------------------------------------

    def start(self, job_id: str) -> Job:
        with self.lock(job_id):
            job = self._job(job_id, "ready")
            if not job.hops:
                raise PipelineError("no_target", "pick the target version first")
            self._leave_out_fixes(job)
            job.state = "running"
            job.hop = job.hops[0]
            job.done_hops = []
            job.error = None
            self.store.save(job)
        self._spawn(job_id, 0, restore=True)
        return job

    def _leave_out_fixes(self, job: Job) -> None:
        """An app left out is uninstalled before the first hop: a fix by the person."""
        recipe = self.store.recipe(job.id)
        have = {(f.kind, f.body) for f in recipe.fixes}
        for app in job.apps:
            if app.state == "left_out" and ("uninstall", app.module) not in have:
                fix = recipe.propose(
                    Fix(
                        hop=job.hops[0],
                        when="pre",
                        kind="uninstall",
                        body=app.module,
                        why=f"{app.module} was left out of the upgrade.",
                        by="person",
                    )
                )
                recipe.approve(fix.id)
        self.store.save_recipe(job.id, recipe)

    def _spawn(self, job_id: str, start_at: int, *, restore: bool = False) -> None:
        thread = threading.Thread(
            target=self._run, args=(job_id, start_at, restore), daemon=True, name=f"job-{job_id}"
        )
        self._threads[job_id] = thread
        thread.start()

    def wait(self, job_id: str, timeout: float = 30.0) -> Job:
        """Wait for the job's thread (tests, the command line)."""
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

    def _run(self, job_id: str, start_at: int, restore: bool) -> None:
        with self._run_lock:
            try:
                self._run_hops(job_id, start_at, restore)
            except RunError as exc:
                self._set(job_id, state="failed", error=Error(exc.reason, exc.detail))
            except Exception as exc:  # the thread must never leave a job running
                detail = f"The worker stopped unexpectedly: {type(exc).__name__}."
                self._set(job_id, state="failed", error=Error("worker_error", detail))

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
        oca = _dep("oca")
        for app in job.apps:
            if app.kind != "oca" or app.state != "found":
                continue
            try:
                oca.fetch(self.job_dir(job_id), app, job.target)
            except oca.FetchFailed as exc:
                raise RunError(exc.reason, exc.detail) from None

    def _run_hops(self, job_id: str, start_at: int, restore: bool) -> None:
        job_dir = self.job_dir(job_id)
        if restore:
            self._fetch_oca(job_id)
            self.runner.restore(job_dir, job_dir / "backup.zip")
        else:
            self.runner.rollback(job_dir, start_at)
        job = self.store.get(job_id)
        for n in range(start_at, len(job.hops)):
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
            if not result.ok:
                self._paused(job_id, label, result.error_tail)
                return
        self._finish(job_id)

    def _paused(self, job_id: str, label: str, tail: str) -> None:
        with self.lock(job_id):
            job = self.store.get(job_id)
            tail = "\n".join(tail.splitlines()[-LOG_LINES:])
            tries = job.tries.get(label, 0)
            if tries >= MAX_FIXES_PER_HOP:
                job.state = "gave_up"
                job.error = Error(
                    "gave_up",
                    f"{hop_words(label)} still fails after {tries} fixes. "
                    "A person needs to take a look.",
                    label,
                    tail,
                )
                self.store.save(job)
                return
            job.state = "needs_fix"
            job.error = Error(
                "hop_failed", summary(tail) or f"{hop_words(label)} stopped.", label, tail
            )
            if self.agent is not None:
                job.report["agent"] = {"busy": True}
            self.store.save(job)
        if self.agent is not None:
            self._propose(job_id)

    def _finish(self, job_id: str) -> None:
        job = self._set(job_id, hop="")
        job_dir = self.job_dir(job_id)
        logs = [Path(h["log"]) for h in job.report.get("hops", []) if h["ok"]]
        checks = _dep("compare").quality(self.runner, job_dir, logs)
        self.runner.pack(job_dir, job_dir / "result.zip", job.target)
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.report["checks"] = checks
            job.state = "done"
            self.store.save(job)
        self.runner.cleanup(job_dir)

    # -- 5. fixes and the chat ---------------------------------------------------

    def propose_fix(self, job_id: str, *, when: str, kind: str, body: str, why: str) -> Fix:
        """A fix from a member's own AI over MCP, for the hop the job stopped at."""
        with self.lock(job_id):
            job = self._job(job_id, "needs_fix")
            recipe = self.store.recipe(job_id)
            try:
                fix = recipe.propose(Fix(hop=job.hop, when=when, kind=kind, body=body, why=why))
            except BadFix as exc:
                raise PipelineError(exc.reason, exc.detail, 422) from None
            self.store.save_recipe(job_id, recipe)
            return fix

    def approve(self, job_id: str, fix_id: str) -> Job:
        with self.lock(job_id):
            job = self._job(job_id, "needs_fix")
            recipe = self.store.recipe(job_id)
            try:
                recipe.approve(fix_id)
            except BadFix as exc:
                raise PipelineError(exc.reason, exc.detail, 404) from None
            self.store.save_recipe(job_id, recipe)
            n = job.hops.index(job.hop)
            job.tries[job.hop] = job.tries.get(job.hop, 0) + 1
            job.state = "running"
            job.error = None
            job.report.pop("agent", None)
            self.store.save(job)
        self._spawn(job_id, n)
        return job

    def reject(self, job_id: str, fix_id: str) -> Job:
        with self.lock(job_id):
            job = self._job(job_id, "needs_fix")
            recipe = self.store.recipe(job_id)
            try:
                recipe.reject(fix_id)
            except BadFix as exc:
                raise PipelineError(exc.reason, exc.detail, 404) from None
            self.store.save_recipe(job_id, recipe)
            return job

    # -- reading -----------------------------------------------------------------

    def read_log(self, job_id: str, hop: str | None = None, lines: int = 200) -> str:
        job = self.store.get(job_id)
        hop = hop or job.hop or (job.hops[-1] if job.hops else "")
        runs = [h for h in job.report.get("hops", []) if h["hop"] == hop]
        if not runs:
            raise PipelineError("no_log", f"no log for {hop or 'this job'} yet", 404)
        path = Path(runs[-1]["log"])
        if not path.exists():
            raise PipelineError("no_log", f"the log of {hop} is gone", 404)
        return "\n".join(path.read_text(errors="replace").splitlines()[-max(1, lines) :])

    def query(self, job_id: str, db: str, sql: str) -> list[dict]:
        if db not in ("ref", "work"):
            raise PipelineError("bad_db", "db is ref (the backup as restored) or work", 422)
        body = sql.strip().rstrip(";")
        if not READ_ONLY.match(body) or ";" in body:
            raise PipelineError("not_read_only", "one SELECT, WITH or EXPLAIN statement only", 422)
        self.store.get(job_id)
        return self.runner.query(self.job_dir(job_id), db, body)

    def result(self, job_id: str) -> Path:
        job = self._job(job_id, "done")
        path = self.job_dir(job.id) / "result.zip"
        if not path.exists():
            raise PipelineError("no_result", "the result zip is gone", 404)
        return path
