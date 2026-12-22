"""The run's edges: cleanup, disk, deadline, retry, approvals, stale answers, fix order."""

import pytest
from engine_fakes import Agent, backup_zip, install

import odoo_open_migrate.runsteps as runsteps_mod
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline, PipelineError
from odoo_open_migrate.runner import HopResult, RunError
from odoo_open_migrate.runner.fake import FakeAgent, FakeRunner


class Runner(FakeRunner):
    """FakeRunner that says which job it cleaned and can break once on a hop."""

    def __init__(self, *args, broken: dict | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.cleaned: list[str] = []
        self.broken = dict(broken or {})  # hop label -> RunError reason, once

    def cleanup(self, job_dir):
        self.cleaned.append(job_dir.name)
        super().cleanup(job_dir)

    def hop(self, job_dir, hop, fixes_pre, fixes_post, addons, neutralize):
        label = f"{hop[0]} to {hop[1]}"
        if label in self.broken:
            raise RunError(self.broken.pop(label), "it broke")
        return super().hop(job_dir, hop, fixes_pre, fixes_post, addons, neutralize)


@pytest.fixture
def make(tmp_path, monkeypatch):
    install(monkeypatch)

    def build(runner=None, agent=None, **kwargs):
        return Pipeline(JobStore(tmp_path / "jobs"), runner or Runner(), agent, **kwargs)

    return build


def ready_job(p, target="19.0", leave_out=True):
    job = p.upload("acme.zip", backup_zip())
    job = p.set_target(job.id, target)
    p.add_code(job.id, "x_custom_quote", github="https://github.com/acme/quote@19.0")
    if leave_out:
        return p.add_code(job.id, "x_theme", leave_out=True)
    return p.add_code(job.id, "x_theme", github="https://github.com/acme/theme@19.0")


def refused(fn, *args, **kwargs) -> PipelineError:
    with pytest.raises(PipelineError) as exc:
        fn(*args, **kwargs)
    return exc.value


# H3: what a run leaves behind ---------------------------------------------------


def test_a_failed_run_and_a_given_up_one_are_cleaned_up_a_paused_one_is_not(make):
    p = make(Runner(broken={"16.0 to 17.0": "pack_failed"}))
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    assert p.wait(job.id).state == "failed"
    assert p.runner.cleaned == [job.id]

    p = make(Runner(fail_hop="16.0 to 17.0", stubborn=True))
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    assert p.wait(job.id).state == "needs_fix"
    assert job.id not in p.runner.cleaned
    job = p.store.get(job.id)
    job.tries = {"16.0 to 17.0": 5}
    p.store.save(job)
    fix = p.propose_fix(job.id, when="pre", kind="sql", body="SELECT 1", why="Try.")
    p.approve(job.id, fix.id)
    assert p.wait(job.id).state == "gave_up"
    assert p.runner.cleaned.count(job.id) == 1


def test_a_worker_error_is_cleaned_up(make):
    class Broken(Runner):
        def snapshot(self, job_dir, n):
            raise ZeroDivisionError

    p = make(Broken())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    assert p.wait(job.id).error.reason == "worker_error"
    assert p.runner.cleaned == [job.id]


def test_startup_cleans_restarted_and_finished_jobs_but_not_paused_ones(make):
    p = make(Runner(fail_hop="16.0 to 17.0"))
    paused = ready_job(p)
    p.start(paused.id, consent=True, door="screen")
    p.wait(paused.id)
    running = ready_job(p)
    job = p.store.get(running.id)
    job.state = "running"
    p.store.save(job)
    uploaded = p.upload("b.zip", backup_zip())

    again = make(Runner())
    assert set(again.runner.cleaned) == {running.id, uploaded.id}
    assert again.store.get(running.id).error.reason == "worker_restarted"


# H4: disk -------------------------------------------------------------------------


def test_too_little_disk_refuses_the_upload_and_the_start(make, tmp_path):
    p = make()
    free = [0]
    p.disk_free = lambda: free[0]
    exc = refused(p.upload, "acme.zip", backup_zip())
    assert (exc.reason, exc.status) == ("no_disk", 507)
    assert not list((tmp_path / "jobs").iterdir())
    free[0] = 10**12
    job = ready_job(p)
    free[0] = 0
    assert refused(p.start, job.id, consent=True, door="screen").reason == "no_disk"
    assert p.store.get(job.id).state == "ready"


# H5: approve and reject --------------------------------------------------------------


def test_approve_takes_only_a_pending_fix_of_the_hop_and_not_while_the_ai_looks(make):
    p = make(Runner(fail_hop="16.0 to 17.0"), Agent())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    recipe = p.store.recipe(job.id)
    left_out = next(f for f in recipe.fixes if f.by == "person")
    assert refused(p.approve, job.id, left_out.id).reason == "fix_not_pending"
    assert refused(p.reject, job.id, left_out.id).reason == "fix_not_pending"
    other = p.propose_fix(job.id, when="pre", kind="sql", body="SELECT 1", why="Try.")
    recipe = p.store.recipe(job.id)
    recipe.get(other.id).hop = "17.0 to 18.0"
    p.store.save_recipe(job.id, recipe)
    exc = refused(p.approve, job.id, other.id)
    assert (exc.reason, exc.status) == ("other_hop", 409)
    assert refused(p.reject, job.id, other.id).reason == "other_hop"

    proposal = p.view(job.id)["proposal"]
    saved = p.store.get(job.id)
    saved.report["agent"]["busy"] = True
    p.store.save(saved)
    assert refused(p.approve, job.id, proposal["id"]).reason == "ai_busy"


def test_approvals_say_who_said_yes_and_through_which_door(make):
    p = make(Runner(fail_hop="16.0 to 17.0"), Agent())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    fix = p.view(job.id)["proposal"]
    p.approve(job.id, fix["id"], door="mcp", sub="person-1")
    approvals = p.wait(job.id).report["approvals"]
    assert [(a["fix"], a["door"], a["sub"]) for a in approvals] == [(fix["id"], "mcp", "person-1")]
    assert approvals[0]["at"]


def test_a_proposal_for_a_failure_the_job_left_behind_is_dropped(make):
    class Late(Agent):
        def propose(self, job, tools):
            saved = tools.pipeline.store.get(job.id)  # meanwhile, the job moved on
            saved.tries = {job.hop: 3}
            tools.pipeline.store.save(saved)
            return super().propose(job, tools)

    p = make(Runner(fail_hop="16.0 to 17.0"), Late())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    job = p.wait(job.id)
    assert p.view(job.id)["proposal"] is None
    assert job.ai_cost_eur == Agent.COST  # what it spent is still counted


# H6: the person's uninstalls run after the agent's pre fixes -----------------------------


def test_an_uninstall_that_needs_an_earlier_fix_gets_it_first(make):
    class NeedsSql(Runner):
        def hop(self, job_dir, hop, fixes_pre, fixes_post, addons, neutralize):
            if hop[0] == "16.0":
                sql_seen = False
                for fix in fixes_pre:
                    sql_seen = sql_seen or fix.kind == "sql"
                    if fix.kind == "uninstall" and not sql_seen:
                        log = job_dir / "logs" / "16.log"
                        log.parent.mkdir(exist_ok=True)
                        log.write_text("ERROR odoo: uninstall of x_theme needs a column\n")
                        return HopResult(False, 0.0, log, "ERROR odoo: needs a column")
            return FakeRunner.hop(self, job_dir, hop, fixes_pre, fixes_post, addons, neutralize)

    p = make(NeedsSql(), Agent())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    assert p.wait(job.id).state == "needs_fix"
    proposal = p.view(job.id)["proposal"]
    assert proposal["kind"] == "sql"
    p.approve(job.id, proposal["id"])
    job = p.wait(job.id)
    assert job.state == "done", job.error
    kinds = [f.kind for f in p.store.recipe(job.id).for_hop("16.0 to 17.0", "pre")]
    assert kinds == ["sql", "uninstall"]


# H7: the target -----------------------------------------------------------------------


def test_start_refuses_a_target_the_job_no_longer_has(make):
    p = make()
    job = ready_job(p)
    exc = refused(p.start, job.id, "18.0")
    assert (exc.reason, exc.status) == ("target_changed", 409)
    assert p.start(job.id, "19", consent=True, door="screen").state == "running"
    assert p.wait(job.id).state == "done"


def test_the_same_target_again_keeps_the_apps_another_one_drops_their_code(make):
    p = make()
    job = ready_job(p)
    code = p.job_dir(job.id) / "code" / "x_custom_quote"
    assert code.is_dir()
    again = p.set_target(job.id, "19.0")
    assert (again.state, [a.state for a in again.apps]) == (job.state, [a.state for a in job.apps])
    assert code.is_dir()
    other = p.set_target(job.id, "18.0")
    assert other.state == "needs_code"
    states = {a.module: a.state for a in other.apps}
    assert (states["x_theme"], states["x_custom_quote"]) == ("left_out", "needs_code")
    assert not code.exists()


# M1: the AI outside the run lock ------------------------------------------------------------


def test_the_proposal_runs_without_holding_the_run_lock(make):
    free = []

    class Checks(Agent):
        def propose(self, job, tools):
            lock = tools.pipeline._run_lock
            free.append(lock.acquire(blocking=False))
            if free[-1]:
                lock.release()
            return super().propose(job, tools)

    p = make(Runner(fail_hop="16.0 to 17.0"), Checks())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    assert free == [True]


# M2: retry ------------------------------------------------------------------------------


def test_a_retryable_failure_before_any_hop_goes_back_to_ready(make, monkeypatch):
    oca = runsteps_mod.oca_mod
    real = oca.fetch
    calls = []

    def flaky(job_dir, app, target):
        calls.append(app.module)
        if len(calls) == 1:
            raise oca.FetchFailed("PyPI did not answer")
        return real(job_dir, app, target)

    monkeypatch.setattr(oca, "fetch", flaky)
    p = make()
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    job = p.wait(job.id)
    assert (job.state, p.view(job.id)["retryable"]) == ("failed", True)
    assert p.retry(job.id).state == "ready"
    p.start(job.id, consent=True, door="screen")
    assert p.wait(job.id).state == "done"


def test_a_retryable_failure_after_a_hop_goes_on_from_the_last_snapshot(make):
    p = make(Runner(broken={"17.0 to 18.0": "docker_failed"}))
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    job = p.wait(job.id)
    assert (job.state, job.error.reason, job.done_hops) == (
        "failed",
        "docker_failed",
        ["16.0 to 17.0"],
    )
    assert p.runner.cleaned == []  # the snapshots stay for the retry
    p.retry(job.id)
    job = p.wait(job.id)
    assert job.state == "done", job.error
    assert ("rollback", 1) in p.runner.calls


def test_a_failure_a_retry_cannot_cure_is_refused(make):
    p = make(Runner(broken={"16.0 to 17.0": "pack_failed"}))
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    assert p.view(job.id)["retryable"] is False
    assert refused(p.retry, job.id).reason == "not_retryable"
    assert refused(p.retry, p.upload("b.zip", backup_zip()).id).reason == "wrong_state"


# M3: 8 hours ---------------------------------------------------------------------------------


def test_a_run_past_eight_hours_stops_with_too_long(make):
    now = [0.0]

    def clock():
        now[0] += 3 * 3600  # every look at the clock, three more hours
        return now[0]

    p = make(clock=clock)
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    job = p.wait(job.id)
    assert (job.state, job.error.reason) == ("failed", "too_long")
    assert "8 hours" in job.error.detail
    assert job.report["run_seconds"] > runsteps_mod.MAX_RUN_SECONDS


# M4: the query rule ----------------------------------------------------------------------------


def test_query_uses_the_shared_rule_caps_rows_and_cells_and_waits_for_the_run(make):
    class Rows(Runner):
        def query(self, job_dir, db, sql, limit=50):
            self.calls.append(("query", db, sql, limit))
            return [{"id": i, "note": "x" * 500} for i in range(50)]

    p = make(Rows(fail_hop="16.0 to 17.0"))
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    rows = p.query(job.id, "work", "-- look\nSELECT id, note FROM res_partner;")
    assert len(rows) == 20
    assert len(rows[0]["note"]) == 203 and rows[0]["note"].endswith("...")
    assert p.runner.calls[-1] == ("query", "work", "SELECT id, note FROM res_partner", 20)
    for sql in ("EXPLAIN SELECT 1", "SELECT 1; SELECT 2", "UPDATE x SET y = 1"):
        assert refused(p.query, job.id, "work", sql).reason == "not_read_only"
    saved = p.store.get(job.id)
    saved.state = "running"
    p.store.save(saved)
    assert refused(p.query, job.id, "work", "SELECT 1").reason == "wrong_state"


def test_a_failing_query_is_a_named_refusal(make):
    class Fails(Runner):
        def query(self, job_dir, db, sql, limit=50):
            raise RunError("query_failed", "relation x does not exist")

    p = make(Fails())
    job = p.upload("a.zip", backup_zip())
    exc = refused(p.query, job.id, "work", "SELECT * FROM x")
    assert (exc.reason, exc.status) == ("query_failed", 422)


# H8: an agent that answers with text only still works ------------------------------------------


def test_the_fake_agent_that_answers_text_only_still_chats(make):
    p = make(Runner(fail_hop="16.0 to 17.0"), FakeAgent())
    job = ready_job(p)
    p.start(job.id, consent=True, door="screen")
    p.wait(job.id)
    assert "x_old_ref" in p.chat(job.id, "Why?")
