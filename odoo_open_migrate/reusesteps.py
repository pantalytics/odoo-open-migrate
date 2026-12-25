"""The answers of an earlier job, given again to a newer backup of the same Odoo.

First a test run, then the same with today's data to go live with: what the person answered for
the first counts for the second. `Pipeline` mixes this in. What goes over, from a finished job
of the same person, version and edition:

- the target;
- an app left out is left out, an app whose code they gave gets the very code that was tested
  (the files, not another look at its repository, which may have moved on);
- the approved fixes of each hop, which is all a second run replays (recipe.py).

What is new in the backup, an app installed since, is asked as always (`needs_code`).
"""

import shutil
from dataclasses import replace

from . import ourapps
from . import sources as sources_mod
from .job import FINISHED, FULL, NO_ROOM, Job, NoJob, PipelineError, now
from .recipe import BadFix, Fix

OTHER_BACKUP = "other_backup"


class ReuseSteps:
    """Mixed into `Pipeline`; uses its `store`, `lock`, `set_target` and `job_dir`."""

    def reuse(self, job_id: str, earlier_id: str, *, door: str = "api", sub: str = "local") -> Job:
        """Answer `job_id` as `earlier_id` was. The caller checked that both are theirs."""
        if job_id == earlier_id:
            raise PipelineError("same_job", "Give the earlier job, not this one.", 422)
        self._job(job_id, "uploaded", "needs_code", "ready")
        earlier = self._job(earlier_id, *FINISHED)
        job = self.store.get(job_id)
        if (job.source, job.edition) != (earlier.source, earlier.edition):
            raise PipelineError(
                OTHER_BACKUP,
                f"The earlier backup was Odoo {earlier.source} {earlier.edition}, this one is "
                f"{job.source} {job.edition}.",
                422,
            )
        self.set_target(job_id, earlier.target)
        with self.lock(job_id):
            job = self._job(job_id, "needs_code", "ready")
            before = {a.module: a for a in earlier.apps}
            job.apps = [self._as_before(job, earlier, a, before.get(a.module)) for a in job.apps]
            self._leave_out_fixes(job)
            self._fixes_again(job, earlier, door, sub)
            job.report["answers_from"] = earlier.id
            self._code_state(job)
            return self.store.save(job)

    def _as_before(self, job: Job, earlier: Job, app, was):
        if was is None or was.state == "needs_code":
            return app
        if was.state == "left_out":
            return sources_mod.leave_out(app)
        if app.kind != "other" or was.kind != "other" or app.module in ourapps.OURS:
            return app  # its code comes from the same place by itself
        there = sources_mod.code_dir(self.job_dir(earlier.id), app.module)
        here = sources_mod.code_dir(self.job_dir(job.id), app.module)
        shutil.rmtree(here, ignore_errors=True)
        try:
            shutil.copytree(there, here)
        except FileNotFoundError:
            raise NoJob(earlier.id) from None  # removed meanwhile
        except (shutil.Error, OSError) as exc:
            shutil.rmtree(here, ignore_errors=True)
            if getattr(exc, "errno", None) in FULL or isinstance(exc, shutil.Error):
                raise NO_ROOM from None
            raise
        return replace(app, state="found", source=was.source, version=was.version, detail="")

    def _fixes_again(self, job: Job, earlier: Job, door: str, sub: str) -> None:
        """The approved fixes, but the ones that leave an app out: those follow the apps."""
        recipe = self.store.recipe(job.id)
        have = {(f.hop, f.when, f.kind, f.body) for f in recipe.fixes}
        approvals = job.report.setdefault("approvals", [])
        for fix in self.store.recipe(earlier.id).fixes:
            same = (fix.hop, fix.when, fix.kind, fix.body)
            left_out = fix.by == "person" and fix.kind == "uninstall"
            if not fix.approved or left_out or same in have or fix.hop not in job.hops:
                continue
            try:
                again = recipe.propose(
                    Fix(fix.hop, fix.when, fix.kind, fix.body, fix.why, by=fix.by)
                )
            except BadFix as exc:  # the rules for a fix became stricter since
                raise PipelineError(exc.reason, exc.detail, 422) from None
            recipe.approve(again.id)
            approvals.append(
                {"fix": again.id, "door": door, "sub": sub, "at": now(), "from": earlier.id}
            )
        self._save_recipe(job, recipe)
