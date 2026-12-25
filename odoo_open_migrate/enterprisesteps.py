"""What the pipeline does for an Enterprise backup: it comes out as Community.

At upload the dump says which modules are Enterprise's (`report.enterprise`). Picking the
target adds two steps around the version hops (community/steps.py) and looks up which open
app takes over which Enterprise app (`report.community.apps`). After the run
`report.community` also says what came along and what did not, and `left_behind.zip` holds
the rest.

A Community backup that is on the target already has no hop either; its one step
(`steps.SAME_VERSION`) goes the same way.
"""

import shutil
from pathlib import Path

from . import backup as backup_mod
from . import backup_dump, editedviews
from .backup_dump import STUDIO
from .community import plan as plan_mod
from .community import steps
from .job import FINISHED, App, Job, PipelineError, is_file
from .modules import community_modules
from .runner import HopResult, RunError
from .sources import MANIFEST, code_dir, read_manifest

NEEDS = (
    "It needs Odoo Enterprise ({needs}), and the result is Odoo Community. "
    "Add code for {target} that works without it, or leave it out of the upgrade."
)
RESULT_IS_COMMUNITY = ("edition_change_not_yet", "The result is always Odoo Community.")


class EnterpriseSteps:
    """Mixed into `Pipeline`; uses its `store` and `runner`."""

    @staticmethod
    def _read_enterprise(job: Job, zip_path: Path) -> None:
        """Fill `report.enterprise`. An Enterprise build with no Enterprise app is Community.

        Raises `backup.Refused`."""
        found = backup_dump.enterprise(zip_path, community_modules(job.source))
        if found.modules:
            job.report["enterprise"] = {"modules": found.modules, "needs": found.needs}
        else:
            job.edition = backup_mod.COMMUNITY

    @staticmethod
    def enterprise_modules(job: Job) -> list[str]:
        return list(job.report.get("enterprise", {}).get("modules", []))

    def _community_modules(self, job: Job, modules: dict[str, str]) -> dict[str, str]:
        """The installed modules without Enterprise's own and Studio's."""
        gone = {*self.enterprise_modules(job), STUDIO}
        if job.edition != backup_mod.ENTERPRISE:
            return modules
        return {m: v for m, v in modules.items() if m not in gone}

    def _own_steps(self, job: Job, target: str) -> None:
        """The steps that are not a version hop, and which open app takes over what.

        Community on the target already: one step instead of the hops."""
        job.report.pop("community", None)
        if job.edition != backup_mod.ENTERPRISE:
            job.hops = job.hops or [steps.SAME_VERSION]
            return
        job.hops = steps.around(job.hops)
        needs = job.report["enterprise"]["needs"]
        for i, app in enumerate(job.apps):
            lean = needs.get(app.was or app.module)
            if lean and app.kind == "other" and app.state == "needs_code":
                job.apps[i].detail = NEEDS.format(needs=", ".join(lean), target=target)
        job.report["community"] = {"apps": plan_mod.as_dicts(self.enterprise_modules(job))}

    def _without_enterprise(self, job: Job, app: App) -> None:
        """New code that still depends on Enterprise is refused, and removed again."""
        folder = code_dir(self.job_dir(job.id), app.module)
        if app.state != "found" or not (folder / app.module / MANIFEST).is_file():
            return
        depends = set(read_manifest(folder / app.module).get("depends", []))
        lean = sorted(depends & set(self.enterprise_modules(job)))
        if lean:
            shutil.rmtree(folder, ignore_errors=True)
            detail = NEEDS.format(needs=", ".join(lean), target=job.target)
            raise PipelineError("needs_enterprise", f"{app.module}: {detail}", 422)

    def _community_step(self, job: Job, label: str, recipe, addons: list[Path]) -> HopResult:
        fixes = (recipe.for_hop(label, "pre"), recipe.for_hop(label, "post"))
        job_dir = self.job_dir(job.id)
        if label == steps.SAME_VERSION:
            return self.runner.same_version(job_dir, job.target, *fixes, addons)
        if label == steps.STRIP:
            modules = self.enterprise_modules(job)
            return self.runner.strip(job_dir, job.source, modules, *fixes)
        plan = plan_mod.plan(self.enterprise_modules(job))
        return self.runner.open_apps(
            *(job_dir, job.target, plan.install, plan.repos, plan.loads, *fixes, addons),
            update=not steps.versions(job.hops),
        )

    def _edited_views(self, job: Job) -> dict | None:
        """`report.community` of a Community backup that went through a version hop: the views
        whose change by hand is gone (editedviews.py). `views_unknown` when nobody could look."""
        if job.edition == backup_mod.ENTERPRISE or steps.SAME_VERSION in job.hops:
            return None
        job_dir = self.job_dir(job.id)
        out = job_dir / "left_behind.zip"
        out.unlink(missing_ok=True)
        try:
            views = editedviews.lost(self.runner, job_dir)
            if views:
                editedviews.pack(self.runner, job_dir, views, out)
        except RunError as exc:
            return {"views": [], "left_behind": None, "views_unknown": exc.reason}
        return {"views": views, "left_behind": {"size": out.stat().st_size} if views else None}

    def _community_done(self, job: Job) -> None:
        """What the open apps step says of itself, onto the report. Under the lock."""
        if steps.OPEN_APPS not in job.done_hops:
            return
        said = self.runner.settled(self.job_dir(job.id))
        said = {k: v for k, v in said.items() if k != "expected"}  # ids, for quality check 1
        path = self.job_dir(job.id) / "left_behind.zip"
        job.report["community"] |= said | {
            "left_behind": {"size": path.stat().st_size} if is_file(path) else None
        }

    def left_behind(self, job_id: str) -> Path:
        """The zip with what did not come along (CSV files, documents, views)."""
        self._job(job_id, *FINISHED)
        path = self.job_dir(job_id) / "left_behind.zip"
        if not is_file(path):
            raise PipelineError("no_left_behind", "This job has nothing that stayed behind.", 404)
        return path
