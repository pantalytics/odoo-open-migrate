import io
import json
import shutil
import zipfile

import pytest
from engine_fakes import Agent, CodeRefused, backup_zip, install, module_zip

import odoo_open_migrate.hops as hops_mod
import odoo_open_migrate.pipeline as pipeline_mod
import odoo_open_migrate.runsteps as runsteps_mod
import odoo_open_migrate.uploadsteps as uploadsteps_mod
from odoo_open_migrate.job import MAX_FIXES_PER_HOP, App, JobStore
from odoo_open_migrate.pipeline import Pipeline, PipelineError
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.stops import summary


@pytest.fixture
def make(tmp_path, monkeypatch):
    install(monkeypatch)

    def build(fail_hop=None, agent=None):
        return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop=fail_hop), agent)

    return build


def ready_job(p, target="19.0"):
    job = p.upload("acme.zip", backup_zip())
    job = p.set_target(job.id, target)
    p.add_code(job.id, "x_custom_quote", github="https://github.com/acme/quote@19.0")
    return p.add_code(job.id, "x_theme", leave_out=True)


def test_upload_reads_the_backup(make):
    job = make().upload("acme.zip", backup_zip())
    assert (job.state, job.source, job.edition, job.modules) == ("uploaded", "16.0", "community", 7)


def test_upload_refuses_what_is_not_a_backup(make, tmp_path):
    with pytest.raises(PipelineError) as exc:
        make().upload("x.zip", b"not a zip")
    assert exc.value.reason == "not_a_zip"
    assert not list((tmp_path / "jobs").iterdir())


@pytest.mark.parametrize(
    ("manifest", "reason"),
    [
        ({"version": "17.2", "major_version": "saas~17.2"}, "saas_series"),
        ({"version": "15.0", "major_version": "15.0"}, "too_old"),
        ({"version": "20.0", "major_version": "20.0"}, "too_new"),
    ],
)
def test_backups_v1_does_not_take_end_failed(make, manifest, reason):
    job = make().upload("acme.zip", backup_zip(**manifest))
    assert job.state == "failed"
    assert job.error.reason == reason
    assert job.error.detail.endswith(".")


def test_target_plans_one_hop_per_version_and_sorts_apps(make):
    p = make()
    job = p.upload("acme.zip", backup_zip())
    job = p.set_target(job.id, "19.0")
    assert job.hops == ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"]
    assert job.state == "needs_code"
    assert {a.module: a.state for a in job.apps} == {
        "web_responsive": "found",
        "x_custom_quote": "needs_code",
        "x_theme": "needs_code",
    }
    assert job.report["not_analysed"][0]["module"] == "l10n_nl"


def test_target_must_be_one_we_run(make):
    p = make()
    job = p.upload("acme.zip", backup_zip())
    with pytest.raises(PipelineError) as exc:
        p.set_target(job.id, "20.0")
    assert exc.value.reason == "target_unsupported"
    with pytest.raises(PipelineError) as exc:
        p.set_target(job.id, "19.0", "enterprise")
    assert exc.value.reason == "edition_change_not_yet"
    assert p.set_target(job.id, "17.0", "community").hops == ["16.0 to 17.0"]


def test_add_code_moves_to_ready_and_refusals_are_named(make):
    p = make()
    job = p.set_target(p.upload("acme.zip", backup_zip()).id, "19.0")
    with pytest.raises(PipelineError) as exc:
        p.add_code(job.id, "x_theme", github="http://example.org/x")
    assert exc.value.reason == "not_github"
    assert p.store.get(job.id).apps[2].detail
    with pytest.raises(PipelineError) as exc:
        p.add_code(job.id, "x_theme", leave_out=True, github="https://github.com/a/b")
    assert exc.value.reason == "one_source"
    with pytest.raises(PipelineError) as exc:
        p.add_code(job.id, "nope", leave_out=True)
    assert exc.value.reason == "no_such_app"
    assert p.add_code(job.id, "x_theme", zip_data=module_zip("x_theme")).state == "needs_code"
    assert p.add_code(job.id, "x_custom_quote", leave_out=True).state == "ready"
    with pytest.raises(PipelineError) as exc:
        p.start(p.upload("b.zip", backup_zip()).id)
    assert exc.value.reason == "wrong_state"


def test_an_app_a_hop_renames_is_left_out_under_its_name_in_the_backup(make, monkeypatch):
    app = App("x_new", "other", was="x_old")
    p = make()
    monkeypatch.setattr(pipeline_mod.modules_mod, "sort_apps", lambda *a, **k: [app])
    job = p.set_target(p.upload("acme.zip", backup_zip()).id, "19.0")
    p.start(p.add_code(job.id, "x_new", leave_out=True).id)
    assert p.wait(job.id).state == "done"
    assert [(f.kind, f.body) for f in p.store.recipe(job.id).fixes] == [("uninstall", "x_old")]


def test_app_code_goes_to_the_last_hop_only(make, monkeypatch):
    """It is for the target version: Odoo 18 does not start with a module that says 19.0."""
    p, given = make(), {}
    hop = p.runner.hop

    def spy(job_dir, label, pre, post, addons):
        given[label[1]] = [path.name for path in addons]
        return hop(job_dir, label, pre, post, addons)

    monkeypatch.setattr(p.runner, "hop", spy)
    p.wait(p.start(ready_job(p).id).id)
    assert given["17.0"] == given["18.0"] == [] and "x_custom_quote" in given["19.0"]


def test_a_clean_run_is_done_with_checks_and_a_19_zip(make):
    p = make()
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.state == "done", job.error
    assert job.done_hops == job.hops
    assert [c["n"] for c in job.report["checks"]] == [7, 8, 12]
    for mode in ("test", "live"):
        with zipfile.ZipFile(p.result(job.id, mode)) as zf:
            assert json.loads(zf.read("manifest.json"))["major_version"] == "19.0"
            assert "dump.sql" in zf.namelist()
    # the left-out app is uninstalled before the first hop, as the person's fix
    fix = p.store.recipe(job.id).fixes[0]
    assert (fix.kind, fix.body, fix.by, fix.approved) == ("uninstall", "x_theme", "person", True)
    assert p.runner.calls[-1] == ("cleanup",)


def test_a_job_refused_at_the_upload_keeps_no_zip(make, tmp_path):
    p = make()
    job = p.upload("acme.zip", backup_zip(version="15.0", major_version="15.0"))
    assert job.state == "failed"
    assert not (tmp_path / "jobs" / job.id / "backup.zip").exists()
    assert p.store.get(job.id).error.reason == "too_old"


def test_the_log_is_read_from_its_end(make, tmp_path):
    p = make()
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    log = tmp_path / "big.log"
    log.write_text("".join(f"line {i}\n" for i in range(100_000)))
    saved = p.store.get(job.id)
    saved.report["hops"][-1]["log"] = str(log)
    p.store.save(saved)
    assert (
        p.read_log(job.id, saved.report["hops"][-1]["hop"], 3)
        == "line 99997\nline 99998\nline 99999"
    )


def test_a_failed_hop_pauses_the_agent_proposes_a_yes_reruns_from_its_snapshot(make):
    agent = Agent()
    p = make(fail_hop="17.0 to 18.0", agent=agent)
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.state == "needs_fix"
    assert job.hop == "17.0 to 18.0"
    assert job.error.reason == "hop_failed"
    assert job.error.detail == 'column "x_old_ref" of relation "res_partner" does not exist'
    assert agent.seen and "x_old_ref" in agent.seen[0]
    view = p.view(job.id)
    assert view["proposal"]["why"] == "Add the missing column back."
    assert view["report"]["agent"] == {
        "busy": False,
        "calls": [{"tool": "read_log", "hop": "17.0 to 18.0", "is_error": False}],
    }

    p.approve(job.id, view["proposal"]["id"])
    job = p.wait(job.id)
    assert job.state == "done", job.error
    assert job.tries == {"17.0 to 18.0": 1}
    assert ("rollback", 1) in p.runner.calls
    # the rerun starts from hop 1's snapshot; only hop 2 is snapshotted again
    after = p.runner.calls[p.runner.calls.index(("rollback", 1)) :]
    assert [c for c in after if c[0] == "snapshot"] == [("snapshot", 2)]


def test_without_an_ai_key_it_pauses_without_a_proposal(make):
    p = make(fail_hop="16.0 to 17.0")
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.state == "needs_fix"
    assert "x_old_ref" in job.error.log_tail
    view = p.view(job.id)
    assert (view["proposal"], view["ai"]) == (None, False)
    with pytest.raises(PipelineError) as exc:
        p.chat(job.id, "why?")
    assert exc.value.reason == "no_ai_key"


def test_reject_drops_the_proposal_and_stays_paused(make):
    p = make(fail_hop="16.0 to 17.0", agent=Agent())
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    fix = p.view(job.id)["proposal"]
    assert p.reject(job.id, fix["id"]).state == "needs_fix"
    assert p.view(job.id)["proposal"] is None
    with pytest.raises(PipelineError) as exc:
        p.approve(job.id, fix["id"])
    assert exc.value.reason == "no_such_fix"


def test_it_gives_up_after_the_tries_per_hop(make):
    p = make(fail_hop="16.0 to 17.0", agent=Agent())
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    p.runner.stubborn = True
    for _ in range(MAX_FIXES_PER_HOP):
        fix = p.propose_fix(job.id, when="pre", kind="sql", body="SELECT 1", why="Try.")
        assert p.wait(job.id).state == "needs_fix"
        p.approve(job.id, fix.id)
        job = p.wait(job.id)
    assert job.state == "gave_up"
    assert job.error.reason == "gave_up"


def test_chat_and_agent_tools(make):
    p = make(fail_hop="16.0 to 17.0", agent=Agent())
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    assert p.chat(job.id, "Why?") == "I looked at 0 row(s). Why?"
    chat = p.store.get(job.id).chat
    assert [m["role"] for m in chat] == ["ai", "person", "ai"]
    assert [m["text"] for m in chat].count("Why?") == 1  # the person's turn, once
    assert "16.0 to 17.0" in p.read_log(job.id)
    with pytest.raises(PipelineError) as exc:
        p.query(job.id, "work", "DELETE FROM res_partner")
    assert exc.value.reason == "not_read_only"
    with pytest.raises(PipelineError) as exc:
        p.query(job.id, "work", "SELECT 1; DROP TABLE x")
    assert exc.value.reason == "not_read_only"


def test_summary_takes_the_last_error_line():
    tail = "INFO a\nERROR odoo.sql_db: bad thing\nINFO b\n"
    assert summary(tail) == "bad thing"
    assert summary("") == ""


def test_the_agents_cost_and_chat_turns_are_kept_on_the_saved_job(make):
    agent = Agent()
    p = make(fail_hop="16.0 to 17.0", agent=agent)
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert job.ai_cost_eur == Agent.COST
    assert job.chat == [{"role": "ai", "text": "Add the missing column back. Shall I?"}]
    p.chat(job.id, "Why?")
    job = p.store.get(job.id)
    assert job.ai_cost_eur == 2 * Agent.COST
    assert [m["role"] for m in job.chat] == ["ai", "person", "ai"]


def test_a_fix_the_person_asks_for_in_the_chat_becomes_the_proposal(make):
    agent = Agent(propose_none=True, fix_in_chat=True)
    p = make(fail_hop="16.0 to 17.0", agent=agent)
    job = ready_job(p)
    p.start(job.id)
    p.wait(job.id)
    assert p.view(job.id)["proposal"] is None
    assert p.chat(job.id, "Please fix it.") == "Add the missing column back. Shall I?"
    proposal = p.view(job.id)["proposal"]
    assert (proposal["hop"], proposal["by"], proposal["approved"]) == (
        "16.0 to 17.0",
        "agent",
        False,
    )
    p.approve(job.id, proposal["id"])
    assert p.wait(job.id).state == "done"


def test_a_damaged_zip_is_refused_and_leaves_no_job_folder(make, tmp_path):
    data = bytearray(backup_zip())
    i = data.index(b"PK\x01\x02")  # the central directory entry of manifest.json
    data[i + 10 : i + 12] = (99).to_bytes(2, "little")  # a compression nobody has
    with pytest.raises(PipelineError) as exc:
        make().upload("x.zip", bytes(data))
    assert (exc.value.reason, exc.value.status) == ("manifest_unreadable", 422)
    assert not list((tmp_path / "jobs").iterdir())


def test_a_backup_over_the_size_cap_is_refused_while_it_streams(make, tmp_path, monkeypatch):
    monkeypatch.setattr(uploadsteps_mod, "MAX_BACKUP_BYTES", 1000)
    monkeypatch.setattr(uploadsteps_mod, "CHUNK", 100)
    for data in (b"x" * 1001, io.BytesIO(b"x" * 5000)):
        with pytest.raises(PipelineError) as exc:
            make().upload("big.zip", data)
        assert (exc.value.reason, exc.value.status) == ("too_big", 413)
    assert not list((tmp_path / "jobs").iterdir())


def test_set_target_names_pypi_and_no_way_refusals(make, monkeypatch):
    p = make()
    job = p.upload("acme.zip", backup_zip())
    sorter = pipeline_mod.modules_mod

    def down(*_args):
        raise sorter.Unreachable("pypi_unreachable", "could not ask PyPI")

    monkeypatch.setattr(sorter, "sort_apps", down)
    with pytest.raises(PipelineError) as exc:
        p.set_target(job.id, "19.0")
    assert (exc.value.reason, exc.value.status) == ("pypi_unreachable", 503)

    def no_way(*_args):
        raise hops_mod.NoWay("too_new", "17.0 is not older than 17.0")

    monkeypatch.setattr(hops_mod, "plan", no_way)
    with pytest.raises(PipelineError) as exc:
        p.set_target(job.id, "19.0")
    assert (exc.value.reason, exc.value.status) == ("too_new", 422)
    assert p.store.get(job.id).state == "uploaded"


def test_a_restart_fails_running_jobs_and_clears_a_busy_agent(make):
    p = make(fail_hop="16.0 to 17.0", agent=Agent())
    running = ready_job(p)
    paused = ready_job(p)
    p.start(paused.id)
    p.wait(paused.id)
    job = p.store.get(running.id)
    job.state, job.hop = "running", "16.0 to 17.0"
    p.store.save(job)
    job = p.store.get(paused.id)
    job.report["agent"] = {"busy": True}
    p.store.save(job)

    again = Pipeline(p.store, FakeRunner(), Agent())
    job = again.store.get(running.id)
    assert (job.state, job.error.reason) == ("failed", "worker_restarted")
    assert job.error.detail == "The worker restarted during the run. Start again."
    job = again.store.get(paused.id)
    assert job.state == "needs_fix"
    assert job.report["agent"]["busy"] is False
    assert job.report["agent"]["reason"] == "worker_restarted"


def test_the_run_fetches_oca_apps_before_the_restore(make):
    p = make()
    job = ready_job(p)
    p.start(job.id)
    assert p.wait(job.id).state == "done"
    assert (p.job_dir(job.id) / "code" / "web_responsive" / "web_responsive").is_dir()
    assert p.runner.calls[0] == ("restore",)


def test_an_oca_app_that_cannot_be_fetched_fails_the_run_with_its_reason(make, monkeypatch):
    oca = runsteps_mod.oca_mod

    def fails(job_dir, app, target):
        raise oca.FetchFailed(f"PyPI has no wheel for {app.module}")

    monkeypatch.setattr(oca, "fetch", fails)
    p = make()
    job = ready_job(p)
    p.start(job.id)
    job = p.wait(job.id)
    assert (job.state, job.error.reason) == ("failed", "oca_fetch_failed")
    assert "web_responsive" in job.error.detail
    assert ("restore",) not in p.runner.calls


def test_a_found_app_without_its_code_folder_stops_the_run(make):
    p = make()
    job = ready_job(p)
    shutil.rmtree(p.job_dir(job.id) / "code" / "x_custom_quote")
    p.start(job.id)
    job = p.wait(job.id)
    assert (job.state, job.error.reason) == ("failed", "code_missing")
    assert "x_custom_quote" in job.error.detail


def test_another_target_keeps_left_out_apps_and_says_which_code_was_reset(make):
    p = make()
    job = ready_job(p)  # x_custom_quote from GitHub, x_theme left out, for 19.0
    job = p.set_target(job.id, "18.0")
    states = {a.module: a.state for a in job.apps}
    assert states["x_theme"] == "left_out" and states["x_custom_quote"] == "needs_code"
    assert job.report["code_reset"] == {"target": "19.0", "modules": ["x_custom_quote"]}
    uninstalls = [f for f in p.store.recipe(job.id).fixes if f.kind == "uninstall"]
    assert [(f.body, f.hop, f.approved) for f in uninstalls] == [("x_theme", "16.0 to 17.0", True)]
    job = p.set_target(job.id, "17.0")  # nothing was given for 18.0: nothing to say
    assert "code_reset" not in job.report


def test_the_code_of_our_open_apps_is_not_asked_of_the_person(make, monkeypatch):
    p, asked = make(), []
    monkeypatch.setattr(
        pipeline_mod.modules_mod,
        "sort_apps",
        lambda modules, source, target: [App(module="pan_sign", kind="other")],
    )
    take = pipeline_mod.sources_mod.from_github

    def from_github(job_dir, app, url, target):
        asked.append((app.module, url, target))
        if target != "19.0":
            raise CodeRefused("clone_failed", f"could not clone branch {target}")
        return take(job_dir, app, url, target)

    monkeypatch.setattr(pipeline_mod.sources_mod, "from_github", from_github)
    job = p.set_target(p.upload("acme.zip", backup_zip()).id, "19.0")
    assert asked == [("pan_sign", "https://github.com/pantalytics/odoo-open-sign", "19.0")]
    assert (job.state, job.apps[0].state) == ("ready", "found")
    job = p.set_target(job.id, "18.0")  # we have no code for it: the person is asked, with why
    assert job.state == "needs_code"
    assert "18.0" in job.apps[0].detail
    assert "code_reset" not in job.report  # nobody gave it
