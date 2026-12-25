"""The orchestration: one job from an uploaded backup to an upgraded zip.

The tool's screens, the HTTP API and the MCP tools all call this and nothing
else (plan 3.5: one set of tools, two doors). A job moves through the states
in `job.py`; each call here checks the state it needs and refuses the rest
with a named reason.

The run itself (restore, then per hop a snapshot and the hop with the
recipe's approved fixes) happens in a background thread (`runsteps.py`).
One run at a time per worker; every change to a job happens under that
job's lock. The agent's steps are in `agentsteps.py`, the upload's in
`uploadsteps.py`, an Enterprise backup's and the one step of a backup that is
on the target already in `enterprisesteps.py`, the results in `resultsteps.py`,
the answers of an earlier job in `reusesteps.py`.
"""

import re
import secrets
import shutil
import threading
from pathlib import Path
from typing import BinaryIO

from . import backup as backup_mod
from . import hops as hops_mod
from . import modules as modules_mod
from . import ourapps
from . import sources as sources_mod
from .agent import MAX_ROWS, capped
from .agentsteps import AgentSteps, ai_working
from .checksteps import MAX_CHECKS, CheckSteps, checking
from .enterprisesteps import RESULT_IS_COMMUNITY, EnterpriseSteps
from .expiry import ExpirySteps, delete_at
from .fixeffect import shown
from .job import Error, Job, JobStore, NoJob, PipelineError, now
from .recipe import BadFix, Fix
from .resultsteps import ResultSteps, problems
from .reusesteps import ReuseSteps
from .runner import RunError, Runner, logtail, readonly
from .runner.logtail import redact
from .runsteps import RETRYABLE, RunSteps, wall_clock
from .stops import odoo
from .uploadsteps import (  # noqa: F401 (MAX_BACKUP_BYTES and too_big for the doors)
    DISK_FACTOR,
    MAX_BACKUP_BYTES,
    UploadSteps,
    too_big,
)

MAX_LOG_LINES = 2000
ASKED_BYTES = 1 << 20  # the answer of a query the AI or a person asks, before it is cut
RESTARTED = "The worker restarted during the run. Start again."


def _series(target: str) -> str:
    try:
        return f"{int(str(target).split('.')[0])}.0"
    except ValueError:
        return str(target)


def _targets(job: Job, major: int) -> list[int]:
    return hops_mod.targets(major, job.edition == backup_mod.ENTERPRISE)


class Pipeline(
    UploadSteps,
    CheckSteps,
    RunSteps,
    ResultSteps,
    ReuseSteps,
    AgentSteps,
    ExpirySteps,
    EnterpriseSteps,
):
    def __init__(self, store: JobStore, runner: Runner, agent=None, *, clock=wall_clock):
        self.store = store
        self.runner = runner
        self.agent = agent  # None: no AI key, the person reads the error alone
        self.clock = clock  # wall clock in seconds; tests pass their own
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._run_lock = threading.Lock()  # one run per worker
        self._threads: dict[str, threading.Thread] = {}
        self._uploading: dict[str, str] = {}  # job id -> owner, while the zip comes in
        self._check_slots = threading.BoundedSemaphore(MAX_CHECKS)  # checks at a time
        self._checks: dict[str, threading.Thread] = {}  # job id -> its check, running
        self._recover()

    def _recover(self) -> None:
        """A run's thread dies with the process: what it left running has failed.

        Then every job that is not running or paused has its containers removed.
        """
        for job in self.store.all():
            agent = job.report.get("agent")
            stale = isinstance(agent, dict) and (agent.get("busy") or agent.get("chatting"))
            if job.state != "running" and not stale:
                continue
            if job.state == "running":
                job.state = "failed"
                job.error = Error("worker_restarted", RESTARTED, job.hop)
            if stale:
                self._agent_state(
                    job,
                    busy=False,
                    reason="worker_restarted",
                    detail="The worker restarted while the AI was looking. Ask it again.",
                )
            self.store.settle(job)
        self._sweep()
        self._resume_checks()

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

    def docker_ok(self) -> bool:
        """Whether the runner has Docker and it answers (a fake runner has none)."""
        check = getattr(self.runner, "check_docker", None)
        if check is None:
            return False
        try:
            check()
        except RunError:
            return False
        return True

    def view(self, job_id: str) -> dict:
        """The job as the screens and tools see it: its state plus the open proposal."""
        job = self.store.get(job_id)
        data = job.to_dict()
        recipe = self.store.recipe(job_id)
        data["proposal"] = next(
            (shown(f) for f in reversed(recipe.pending()) if f.hop == job.hop), None
        )
        data["fixes"] = [shown(f) for f in recipe.fixes]
        data["ai"] = self.agent is not None
        major = re.search(r"(\d+)\.", job.source)
        open_ = job.state in ("uploaded", "needs_code", "ready") and major
        data["targets"] = [f"{t}.0" for t in _targets(job, int(major[1]))] if open_ else []
        reason = job.error.reason if job.error else ""
        data["retryable"] = job.state == "needs_fix" or (
            job.state == "failed" and reason in RETRYABLE
        )
        data["checking"] = checking(job)
        data["problems"] = problems(job.report.get("checks", []))
        data["delete_at"] = delete_at(job)
        return data

    def report(self, job_id: str) -> dict:
        """`{job, state, problems, error, report}`: the same for the API and MCP."""
        data = self.view(job_id)
        return {"job": data["id"], "state": data["state"]} | {
            k: data[k] for k in ("problems", "error", "report")
        }

    # -- 2. target -----------------------------------------------------------

    def set_target(self, job_id: str, target: str, edition: str | None = None) -> Job:
        """Pick the target. The same target again changes nothing; another one sorts the
        apps again and removes the code given for them (it was for the other version),
        named in `report.code_reset`; an app left out stays left out."""
        with self.lock(job_id):
            job = self._job(job_id, "uploaded", "needs_code", "ready")
            major = int(job.source.split(".")[0])
            allowed = _targets(job, major)
            try:
                want = int(str(target).split(".")[0])
            except ValueError:
                want = -1
            if want not in allowed:
                names = ", ".join(f"Odoo {t}" for t in allowed)
                raise PipelineError(
                    "target_unsupported", f"{odoo(job.source)} can go to {names}.", 422
                )
            if edition and edition != backup_mod.COMMUNITY:
                raise PipelineError(*RESULT_IS_COMMUNITY, 422)
            if job.target == f"{want}.0" and job.state in ("needs_code", "ready"):
                return job
            try:
                hops = [hops_mod.label(h) for h in hops_mod.plan(major, want)]
                modules = backup_mod.read(self.job_dir(job_id) / "backup.zip").modules
                modules = self._community_modules(job, modules)
                apps = modules_mod.sort_apps(modules, job.source, f"{want}.0")
                not_analysed = modules_mod.odoo_modules_not_analysed(
                    modules, job.source, f"{want}.0"
                )
            except hops_mod.NoWay as exc:
                raise PipelineError(exc.reason, exc.detail, 422) from None
            except modules_mod.Unreachable as exc:
                raise PipelineError(exc.reason, exc.detail, 503) from None
            # Code given was for the old target and goes; an app left out stays out.
            out = {a.was or a.module for a in job.apps if a.state == "left_out"}
            given = sorted(
                a.module
                for a in job.apps
                if a.state == "found" and a.kind == "other" and a.module not in ourapps.OURS
            )
            apps = [sources_mod.leave_out(a) if (a.was or a.module) in out else a for a in apps]
            job.report.pop("code_reset", None)
            if job.target:
                shutil.rmtree(self.job_dir(job_id) / "code", ignore_errors=True)
                reset = [m for m in given if any(a.module == m for a in apps)]
                if reset:
                    job.report["code_reset"] = {"target": job.target, "modules": reset}
            apps = ourapps.with_code(
                self.job_dir(job_id),
                apps,
                f"{want}.0",
                sources_mod.from_github,
                sources_mod.CodeRefused,
            )
            job.target, job.hops, job.apps = f"{want}.0", hops, apps
            job.report["not_analysed"] = not_analysed
            self._own_steps(job, job.target)
            self._leave_out_fixes(job)
            self._code_state(job)
            return self.store.save(job)

    @staticmethod
    def _code_state(job: Job) -> None:
        job.state = "needs_code" if any(a.state == "needs_code" for a in job.apps) else "ready"

    # -- 3. new code for apps --------------------------------------------------

    def scratch(self, job_id: str) -> Path:
        """A path in the job's folder for an upload on its way in (the caller removes it)."""
        self.store.get(job_id)
        return self.job_dir(job_id) / f".upload-{secrets.token_hex(4)}.zip"

    def takes_code(self, job_id: str, module: str) -> tuple[Job, int]:
        """The job and which of its apps `module` is, while it takes code for one."""
        job = self._job(job_id, "needs_code", "ready")
        index = next((i for i, a in enumerate(job.apps) if a.module == module), None)
        if index is None:
            raise PipelineError("no_such_app", f"{module} is not an app of this job", 404)
        return job, index

    def add_code(
        self,
        job_id: str,
        module: str,
        *,
        zip_data: bytes | BinaryIO | None = None,
        github: str | None = None,
        leave_out: bool = False,
    ) -> Job:
        given = sum([zip_data is not None, bool(github), bool(leave_out)])
        if given != 1:
            raise PipelineError(
                "one_source", "give one of: a zip, a GitHub URL, or leave the app out", 422
            )
        with self.lock(job_id):
            job, index = self.takes_code(job_id, module)
            app = job.apps[index]
            try:
                if leave_out:
                    app = sources_mod.leave_out(app)
                elif github:
                    app = sources_mod.from_github(self.job_dir(job_id), app, github, job.target)
                else:
                    app = sources_mod.from_zip(self.job_dir(job_id), app, zip_data, job.target)
                self._without_enterprise(job, app)
            except sources_mod.CodeRefused as exc:
                job.apps[index].detail = exc.detail
                self.store.save(job)
                status = 413 if exc.reason == "too_big" else 422
                raise PipelineError(exc.reason, exc.detail, status) from None
            job.apps[index] = app
            self._code_state(job)
            return self.store.save(job)

    # -- 4. run ----------------------------------------------------------------

    def start(self, job_id: str, target: str | None = None) -> Job:
        """Start the run. `target` is the version the screen showed; another is refused.

        The check after upload must have passed (`check_not_passed`, `checking`).
        """
        with self.lock(job_id):
            job = self._job(job_id, "ready")
            self._require_check(job)
            if not job.hops:
                raise PipelineError("no_target", "pick the target version first")
            if target is not None and _series(target) != job.target:
                raise PipelineError(
                    "target_changed",
                    f"This job now goes to {odoo(job.target)}, not {odoo(_series(target))}. "
                    "Reload to see it.",
                )
            size = (self.job_dir(job_id) / "backup.zip").stat().st_size
            self._disk(size * (DISK_FACTOR + len(job.hops)))
            self._leave_out_fixes(job)
            job.state = "running"
            job.hop = job.hops[0]
            job.done_hops = []
            job.error = None
            job.report["run_seconds"] = 0.0
            self.store.save(job)
        self._spawn(job_id, 0, "restore")
        return job

    def _leave_out_fixes(self, job: Job) -> None:
        """An app left out is uninstalled before the first hop: a fix by the person.

        Rebuilt from the apps as they are now on every start and target change, so
        an app given its code after a retry or another target is not uninstalled.
        """
        recipe = self.store.recipe(job.id)
        out = {a.was or a.module for a in job.apps if a.state == "left_out"}
        first = job.hops[0] if job.hops else ""
        recipe.fixes = [
            f
            for f in recipe.fixes
            if not (f.by == "person" and f.kind == "uninstall")
            or (f.body in out and f.hop == first)
        ]
        have = {(f.kind, f.body) for f in recipe.fixes}
        for app in job.apps:
            if app.state == "left_out" and ("uninstall", app.was or app.module) not in have:
                fix = recipe.propose(
                    Fix(
                        hop=job.hops[0],
                        when="pre",
                        kind="uninstall",
                        body=app.was or app.module,
                        why=f"{app.module} was left out of the upgrade.",
                        by="person",
                    )
                )
                recipe.approve(fix.id)
        self._save_recipe(job, recipe)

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
            self._save_recipe(job, recipe)
            return fix

    @staticmethod
    def _pending(recipe, job: Job, fix_id: str) -> Fix:
        try:
            fix = recipe.get(fix_id)
        except BadFix as exc:
            raise PipelineError(exc.reason, exc.detail, 404) from None
        if fix.approved:
            raise PipelineError("fix_not_pending", "This fix was already approved.")
        if fix.hop != job.hop:
            raise PipelineError(
                "other_hop", f"This fix is for {fix.hop}; the job stopped at {job.hop}."
            )
        return fix

    def approve(self, job_id: str, fix_id: str, *, door: str = "api", sub: str = "local") -> Job:
        """A person's yes: the fix joins the recipe and its hop runs again from its snapshot.

        `door` (screen, api or mcp) and `sub` say who said yes, in `report.approvals`.
        """
        with self.lock(job_id):
            job = self._job(job_id, "needs_fix")
            if ai_working(job):
                raise PipelineError("ai_busy", "The AI is still looking. Try again in a moment.")
            recipe = self.store.recipe(job_id)
            fix = self._pending(recipe, job, fix_id)
            recipe.approve(fix.id)
            self.store.save_recipe(job_id, recipe)
            job.report.setdefault("approvals", []).append(
                {"fix": fix.id, "door": door, "sub": sub, "at": now()}
            )
            n = job.hops.index(job.hop)
            job.tries[job.hop] = job.tries.get(job.hop, 0) + 1
            job.state = "running"
            job.error = None
            self._agent_state(job, busy=False)
            self.store.save(job)
        self._spawn(job_id, n, "rollback")
        return job

    def reject(self, job_id: str, fix_id: str) -> Job:
        with self.lock(job_id):
            job = self._job(job_id, "needs_fix")
            recipe = self.store.recipe(job_id)
            recipe.reject(self._pending(recipe, job, fix_id).id)
            self.store.save_recipe(job_id, recipe)
            return job

    # -- reading -----------------------------------------------------------------

    def read_log(self, job_id: str, hop: str | None = None, lines: int = 200) -> str:
        """The last `lines` lines (at most 2000) of a hop's log, as written."""
        job = self.store.get(job_id)
        hop = hop or job.hop or (job.hops[-1] if job.hops else "")
        runs = [h for h in job.report.get("hops", []) if h["hop"] == hop]
        if not runs:
            raise PipelineError("no_log", f"no log for {hop or 'this job'} yet", 404)
        path = Path(runs[-1]["log"])
        if not path.exists():
            raise PipelineError("no_log", f"the log of {hop} is gone", 404)
        lines = max(1, min(int(lines), MAX_LOG_LINES))
        return "\n".join(logtail.tail(path, lines))

    def log_text(self, job_id: str, hop: str | None = None, lines: int = 200) -> str:
        """`read_log` with quoted values taken out line by line: what leaves the worker."""
        return "\n".join(redact(line) for line in self.read_log(job_id, hop, lines).splitlines())

    def query(self, job_id: str, db: str, sql: str) -> list[dict]:
        """One read-only statement (`runner.readonly.check`), at most 20 rows, cells cut."""
        if db not in ("ref", "work"):
            raise PipelineError("bad_db", "db is ref (the backup as restored) or work", 422)
        job = self.store.get(job_id)
        if job.state == "running":
            raise PipelineError("wrong_state", "the upgrade is running; ask again once it stops")
        try:
            statement = readonly.check(sql)
            rows = self.runner.query(
                self.job_dir(job_id), db, statement, MAX_ROWS, max_bytes=ASKED_BYTES
            )
        except RunError as exc:
            raise PipelineError(exc.reason, exc.detail, 422) from None
        return capped(rows)
