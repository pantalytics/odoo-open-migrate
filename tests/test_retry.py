"""Retry: going on from where a run broke, and an app left out that gets its code later."""

import pytest
from engine_fakes import install
from test_runsteps import Runner, ready_job

from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError


@pytest.fixture
def make(tmp_path, monkeypatch):
    install(monkeypatch)
    return lambda runner: Pipeline(JobStore(tmp_path / "jobs"), runner)


class PackBreaksOnce(Runner):
    packs = 0

    def pack(self, job_dir, out_zip, version):
        self.packs += 1
        if self.packs == 1:
            raise RunError("image_pull_failed", "the pull broke")
        return super().pack(job_dir, out_zip, version)


def test_a_retry_after_every_hop_passed_only_checks_and_packs_again(make):
    p = make(PackBreaksOnce())
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert (job.state, job.error.reason, job.done_hops) == ("failed", "image_pull_failed", job.hops)
    assert p.view(job.id)["retryable"] is True
    before = len(p.runner.calls)
    p.retry(job.id)
    job = p.wait(job.id)
    assert job.state == "done", job.error
    again = [c[0] for c in p.runner.calls[before:]]
    assert "hop" not in again and "rollback" not in again and "restore" not in again


class SnapshotBreaksOnce(Runner):
    broke = False

    def snapshot(self, job_dir, n):
        if n == 1 and not self.broke:
            self.broke = True
            raise RunError("snapshot_failed", "the disk was full")
        return super().snapshot(job_dir, n)


def test_a_retry_after_a_broken_snapshot_takes_that_snapshot_again(make):
    p = make(SnapshotBreaksOnce())
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert (job.state, job.error.reason, job.done_hops) == (
        "failed",
        "snapshot_failed",
        ["16.0 to 17.0"],
    )
    before = len(p.runner.calls)
    p.retry(job.id)
    job = p.wait(job.id)
    assert job.state == "done", job.error
    again = p.runner.calls[before:]
    assert again[0] == ("snapshot", 1)
    assert not [c for c in again if c[0] in ("rollback", "restore")]


class NoSnapshots(Runner):
    """Snapshot 1 breaks once; going back to a snapshot never finds one."""

    broke = False

    def snapshot(self, job_dir, n):
        if n == 1 and not self.broke:
            self.broke = True
            raise RunError("snapshot_failed", "the disk was full")
        return super().snapshot(job_dir, n)

    def rollback(self, job_dir, n):
        raise RunError("snapshot_failed", f"there is no snapshot {n}")


def test_a_rollback_that_finds_no_snapshot_falls_back_to_a_fresh_start(make):
    p = make(NoSnapshots(broken={"17.0 to 18.0": "docker_failed"}))
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    p.retry(job.id)  # the snapshot again, then 17 to 18 breaks: its snapshot is kept
    job = p.wait(job.id)
    assert (job.state, job.error.reason) == ("failed", "docker_failed")
    p.retry(job.id)  # the rollback finds nothing
    job = p.wait(job.id)
    assert (job.state, job.error.reason) == ("failed", "snapshot_failed")
    assert "snapshots_kept" not in job.report
    assert p.runner.cleaned == [job.id]
    assert p.retry(job.id).state == "ready"
    p.start(job.id)
    assert p.wait(job.id).state == "done"


class RestoreBreaksOnce(Runner):
    broke = False

    def restore(self, job_dir, backup_zip):
        if not self.broke:
            self.broke = True
            raise RunError("restore_failed", "it broke")
        return super().restore(job_dir, backup_zip)


def uninstalls(p, job_id):
    return [(f.body, f.by) for f in p.store.recipe(job_id).fixes if f.kind == "uninstall"]


def test_an_app_left_out_then_given_its_code_after_a_retry_is_not_uninstalled(make):
    p = make(RestoreBreaksOnce())
    job = ready_job(p)  # x_theme left out
    p.start(job.id)
    assert p.wait(job.id).error.reason == "restore_failed"
    assert uninstalls(p, job.id) == [("x_theme", "person")]
    p.retry(job.id)
    p.add_code(job.id, "x_theme", github="https://github.com/acme/theme@19.0")
    p.start(job.id)
    assert p.wait(job.id).state == "done"
    assert uninstalls(p, job.id) == []
    first = next(c for c in p.runner.calls if c[0] == "hop")
    assert first == ("hop", "16.0 to 17.0", 0)


def test_another_target_keeps_the_uninstall_of_an_app_left_out_once(make):
    p = make(RestoreBreaksOnce())
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    p.retry(job.id)
    assert uninstalls(p, job.id) == [("x_theme", "person")]
    p.set_target(job.id, "18.0")
    assert uninstalls(p, job.id) == [("x_theme", "person")]  # still left out, not twice


class HopFailsOnce(Runner):
    """17 to 18 fails once, as after a passing fault or one of ours that is mended by now."""

    def __init__(self):
        super().__init__(fail_hop="17.0 to 18.0")

    def hop(self, *args):
        result = super().hop(*args)
        if not result.ok:
            self.fail_hop = None
        return result


def test_a_paused_job_runs_its_hop_again_without_a_fix(make):
    p = make(HopFailsOnce())
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert (job.state, job.hop) == ("needs_fix", "17.0 to 18.0")
    assert p.view(job.id)["retryable"] is True
    before = len(p.runner.calls)
    assert p.retry(job.id).state == "running"
    job = p.wait(job.id)
    assert (job.state, job.error, job.tries) == ("done", None, {})
    again = p.runner.calls[before:]
    assert again[0] == ("rollback", 1)
    assert not [c for c in again if c[0] == "restore"]
    assert [h["ok"] for h in job.report["hops"] if h["hop"] == "17.0 to 18.0"] == [False, True]


def test_trying_again_leaves_the_proposal_waiting_and_does_not_run_it(make):
    p = make(Runner(fail_hop="17.0 to 18.0"))
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    fix = p.propose_fix(job.id, when="pre", kind="sql", body="UPDATE a SET b = 1;", why="because")
    p.retry(job.id)
    job = p.wait(job.id)
    assert (job.state, job.tries) == ("needs_fix", {})
    assert p.view(job.id)["proposal"]["id"] == fix.id
    assert not p.store.recipe(job.id).get(fix.id).approved


def test_a_paused_job_waits_for_the_ai_before_it_tries_again(make):
    p = make(Runner(fail_hop="17.0 to 18.0"))
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    job.report["agent"] = {"busy": True}
    p.store.save(job)
    with pytest.raises(PipelineError) as refused:
        p.retry(job.id)
    assert refused.value.reason == "ai_busy"
    assert p.store.get(job.id).state == "needs_fix"
