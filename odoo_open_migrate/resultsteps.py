"""The end of a job: the checks, the two results, and which of them a person takes.

`Pipeline` mixes this in. Every hop passed; `_finish` runs the quality checks and has the
runner write the finished database twice (runner/packing.py):

- `test`: a test copy. Mail, scheduled actions, incoming mail, payments and webhooks are off
  and Odoo shows its own banner, on the login page too. What a door gives when nothing is said.
- `live`: to go live with, as it was at the customer. `report.result.live.starts` says what
  starts again in it.

Nothing is run again for the choice: it is made at the download, as often as wanted. A program
that builds a server must say which of the two it wants (`mode_needed`, server/links.py).

A job with a check that failed, or did not finish, ends as `needs_review` and not as `done`:
both results are there, and `problems` says what a person has to look at first.
"""

import hashlib
from pathlib import Path

from . import compare as compare_mod
from .job import FINISHED, Error, Job, PipelineError, is_file

TEST, LIVE = "test", "live"
MODES = (TEST, LIVE)
NOT_RUN = "not run"  # compare.py ("not run in v1"): a check we do not have, no news on this job
OLD_RESULT = "result_from_older_version"
OLD = (
    "This upgrade was finished by an older version of the tool, without a choice between a "
    "test copy and going live. Try again to make both."
)


def problems(checks: list[dict]) -> list[dict]:
    """The checks a person has to look at: `{n, name, detail, failed}`; not `failed` when the
    check itself did not finish, so nobody knows."""
    return [
        {
            "n": c["n"],
            "name": c["name"],
            "detail": c.get("detail") or "",
            "failed": c["ok"] is False,
        }
        for c in checks
        if c["ok"] is False or (c["ok"] is None and not str(c.get("detail")).startswith(NOT_RUN))
    ]


def check_mode(mode: str | None, *, default: str | None = None) -> str:
    mode = str(mode or default or "")
    if not mode:
        raise PipelineError(
            "mode_needed",
            "Say which result: test (a test copy that sends nothing) or live (to go live with).",
            422,
        )
    if mode not in MODES:
        raise PipelineError("bad_mode", "mode is test or live", 422)
    return mode


class ResultSteps:
    """Mixed into `Pipeline`; uses its `store`, `runner` and `lock`."""

    def _finish(self, job_id: str) -> None:
        job = self._set(job_id, hop="")
        job_dir = self.job_dir(job_id)
        logs = [Path(h["log"]) for h in job.report.get("hops", []) if h["ok"]]
        addons = self._addons(job)
        checks = compare_mod.quality(
            self.runner,
            job_dir,
            logs,
            self.enterprise_modules(job),
            hops=job.hops,
            target=job.target,
            addons=addons,
        )
        opened = job_dir / "open" / "addons"  # the open apps' code (runner/community.py)
        live, test = self._result_path(job_id, LIVE), self._result_path(job_id, TEST)
        said = self.runner.copies(
            job_dir, live, test, job.target, [*addons, *([opened] if opened.is_dir() else [])]
        )
        edited = self._edited_views(job)
        result = {TEST: _packed(test), LIVE: _packed(live) | said}
        with self.lock(job_id):
            job = self.store.get(job_id)
            job.report["checks"] = checks
            job.report["result"] = result
            if edited is not None:
                job.report["community"] = edited
            self._community_done(job)
            job.state = "needs_review" if problems(checks) else "done"
            self.store.save(job)
        self._cleanup(job_id)

    def _result_path(self, job_id: str, mode: str) -> Path:
        return self.job_dir(job_id) / f"result-{mode}.zip"

    def result(self, job_id: str, mode: str = TEST) -> Path:
        mode = check_mode(mode)
        self._job(job_id, *FINISHED)
        path = self._result_path(job_id, mode)
        if not is_file(path):
            raise PipelineError("no_result", "the result zip is gone", 404)
        return path

    def _old_result(self, job: Job) -> bool:
        """At startup: a finished job from before there were two results (its one zip could
        still send). It stops, and a retry runs it again from its backup."""
        old = self.job_dir(job.id) / "result.zip"
        if job.state != "done" or not old.exists():
            return False
        job.state, job.error = "failed", Error(OLD_RESULT, OLD)
        old.unlink()
        return True


def _packed(path: Path) -> dict:
    with path.open("rb") as fh:
        sha256 = hashlib.file_digest(fh, "sha256").hexdigest()
    return {"size": path.stat().st_size, "sha256": sha256}
