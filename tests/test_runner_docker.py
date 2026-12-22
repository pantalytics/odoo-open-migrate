import json
import subprocess

import pytest
from fake_docker import FakeDocker, sql_of

from odoo_open_migrate import deviations
from odoo_open_migrate.recipe import Fix
from odoo_open_migrate.runner import RunError, fixes
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import DATA_DIR, OPENUPGRADELIB_COMMIT

OWN = "OWNER odoo "  # every job database belongs to the owner, not the superuser
FC = "STRATEGY FILE_COPY"


def has(*words):
    return lambda cmd, inp: all(w in cmd for w in words)


def fed(text):
    return lambda cmd, inp: text in (sql_of(cmd, inp) or "")


@pytest.fixture
def docker(monkeypatch):
    fake = FakeDocker()
    fake.on(has("inspect", "-f"), stdout="true\n")  # the job's PostgreSQL runs
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


@pytest.fixture
def runner(tmp_path, monkeypatch):
    r = DockerRunner(cache_dir=tmp_path / "cache")
    monkeypatch.setattr(r, "openupgrade", lambda a, b: tmp_path / "ou")
    monkeypatch.setattr(r, "openupgradelib", lambda: tmp_path / "oulib")
    return r


@pytest.fixture
def job(tmp_path):
    folder = tmp_path / "abc123"
    folder.mkdir()
    return folder


def fix(kind, body, when="pre", fid=None):
    f = Fix(hop="18.0 to 19.0", when=when, kind=kind, body=body, why="test", approved=True)
    if fid:
        f.id = fid
    return f


def test_hop_runs_steps_in_order(docker, runner, job, tmp_path):
    addons = tmp_path / "addons"
    addons.mkdir()
    pre = [fix("sql", "UPDATE a SET b = 1;", fid="p1"), fix("rename", "old_mod new_mod", fid="p2")]
    post = [fix("sql", "UPDATE c SET d = 2;", when="post", fid="q1")]
    result = runner.hop(job, ("18.0", "19.0"), pre, post, [addons], True)
    assert result.ok, result.error_tail
    assert result.log == job / "logs" / "18.0-19.0.log"
    inputs = [i for i in docker.psql_inputs() if i != "SELECT 1"]  # the admin probe
    assert inputs[0] == fixes.NEUTRALIZE_SQL
    ours = deviations.for_hop("18.0 to 19.0")
    before = [d.pre_sql() for d in ours if d.pre_sql()]
    after = [d.sql() for d in ours if d.sql()]
    assert before and after
    # The recipe comes last on either side of OpenUpgrade: it has the last word.
    recipe = 1 + len(before)
    assert inputs[1:recipe] == before
    assert inputs[recipe] == "UPDATE a SET b = 1;"
    rename = "UPDATE ir_module_module SET name = 'new_mod' WHERE name = 'old_mod'"
    assert rename in inputs[recipe + 1]
    assert inputs[recipe + 2 :] == [*after, "UPDATE c SET d = 2;", fixes.NEUTRALIZE_SQL]
    # Every fix runs in one transaction that stops at the first error.
    for call in docker.calls:
        if "psql" in call["cmd"] and sql_of(call["cmd"]) in inputs:
            assert "--single-transaction" in call["cmd"] and "ON_ERROR_STOP=1" in call["cmd"]
            # As `psql -c`, never on stdin, where psql would read meta-commands.
            assert call["input"] is None and "-i" not in call["cmd"]
            assert any(a.startswith("PGOPTIONS=-c statement_timeout=") for a in call["cmd"])
    # OpenUpgrade runs between the pre and the post fixes, our own step right after it.
    order = [
        i
        for i, c in enumerate(docker.calls)
        if ("psql" in c["cmd"] and sql_of(c["cmd"]) in inputs) or "/usr/bin/odoo" in c["cmd"]
    ]
    kinds = ["odoo" if "/usr/bin/odoo" in docker.calls[i]["cmd"] else "sql" for i in order]
    assert kinds == ["sql"] * (3 + len(before)) + ["odoo"] + ["sql"] * (len(after) + 2)
    log = result.log.read_text()
    assert log.index("pre fix p1") < log.index("pre fix p2") < log.index("openupgrade")
    assert log.index("openupgrade") < log.index("own step tax_tags_19") < log.index("post fix q1")
    assert log.index("post fix q1") < log.index("neutralize again")


def test_hop_command_line(docker, runner, job, tmp_path):
    addons = tmp_path / "addons"
    addons.mkdir()
    runner.hop(job, ("18.0", "19.0"), [], [], [addons], True)
    (run,) = docker.odoo_runs()
    cmd = run["cmd"]
    image = cmd[cmd.index("/usr/bin/odoo") + 1]
    assert image == "mirror.gcr.io/library/odoo:19.0"
    args = cmd[cmd.index(image) + 1 :]
    assert "--db_host=oom-abc123-db" in args and args[args.index("-d") + 1] == "work"
    paths = "/usr/lib/python3/dist-packages/odoo/addons,/ou,/mnt/addons/0"
    assert f"--addons-path={paths}" in args
    for flag in (
        "--upgrade-path=/ou/openupgrade_scripts/scripts",
        "--update=all",
        "--load=base,web,openupgrade_framework",
        "--stop-after-init",
        "--no-http",
        "--max-cron-threads=0",
        *fixes.NEUTRALIZE_ARGS,
    ):
        assert flag in args
    assert f"{tmp_path / 'ou'}:/ou:ro" in cmd and f"{tmp_path / 'oulib'}:/oulib:ro" in cmd
    assert "PYTHONPATH=/oulib" in cmd and f"{addons.resolve()}:/mnt/addons/0:ro" in cmd
    assert "--network" in cmd and cmd[cmd.index("--network") + 1] == "oom-abc123-net"
    assert cmd[cmd.index("--name") + 1] == "oom-abc123-odoo"
    # Work's filestore (not ref's nor the snapshots') is handed to the image's odoo user first.
    chown = [c for c in docker.calls if any("chown" in a for a in c["cmd"])]
    script = chown[0]["cmd"][-1]
    assert "chown -R odoo:odoo /var/lib/odoo/filestore/work " in script
    assert "-R odoo:odoo /var/lib/odoo " not in script and "/filestore/ref" not in script
    assert chown[0]["cmd"][chown[0]["cmd"].index("--network") + 1] == "none"
    assert docker.calls.index(chown[0]) < docker.calls.index(run)


def test_a_hop_that_is_not_switched_on_is_refused(docker, runner, job):
    with pytest.raises(RunError) as err:
        runner.hop(job, ("19.0", "20.0"), [], [], [], True)
    assert err.value.reason == "target_unsupported"
    assert not docker.odoo_runs()


def test_the_trial_hop_runs_our_scripts(docker, runner, job, tmp_path):
    theirs = tmp_path / "ou" / "openupgrade_scripts" / "scripts" / "account" / "20.0.1.6"
    theirs.mkdir(parents=True)
    (theirs / "noupdate_changes.xml").write_text("<odoo/>")
    runner.trial = True
    runner.hop(job, ("19.0", "20.0"), [], [], [], True)
    cmd = docker.odoo_runs()[0]["cmd"]
    placed = job / "own_scripts"
    assert "--upgrade-path=/own" in cmd and f"{placed}:/own:ro" in cmd
    folder = placed / "account" / "20.0.1.6"
    assert {f.name for f in folder.iterdir()} == {
        "noupdate_changes.xml",
        "pre-migration.py",
        "post-migration.py",
        "end-migration.py",
    }


def test_no_neutralize_in_production(docker, runner, job):
    runner.hop(job, ("18.0", "19.0"), [], [], [], False)
    assert fixes.NEUTRALIZE_SQL not in docker.psql_inputs()
    assert "--smtp-port=9" not in docker.odoo_runs()[0]["cmd"]


def test_failed_fix_stops_the_hop(docker, runner, job):
    docker.on(fed("broken"), returncode=3, stdout="psql:<stdin>:1: ERROR:  bad value 'Acme BV'\n")
    pre = [fix("sql", "SELECT broken", fid="b1"), fix("sql", "SELECT 2", fid="b2")]
    result = runner.hop(job, ("18.0", "19.0"), pre, [], [], False)
    assert not result.ok
    assert "ERROR" in result.error_tail and "Acme" not in result.error_tail
    assert docker.odoo_runs() == []
    assert "SELECT 2" not in docker.psql_inputs()
    assert "pre fix b1 (sql) failed" in result.log.read_text()


def test_failed_upgrade_is_not_ok(docker, runner, job):
    docker.on(
        has("/usr/bin/odoo"), returncode=255, stdout="Traceback (most recent call last):\nboom\n"
    )
    result = runner.hop(job, ("18.0", "19.0"), [], [], [], False)
    assert not result.ok and result.error_tail.startswith("Traceback")


def test_uninstall_runs_odoo_shell_on_the_source(docker, runner, job):
    states = iter(["installed", "uninstalled"])
    docker.on(fed("SELECT coalesce((SELECT state"), stdout=lambda c, i: next(states) + "\n")
    result = runner.hop(job, ("18.0", "19.0"), [fix("uninstall", "old_mod")], [], [], False)
    assert result.ok, result.error_tail
    shell, upgrade = docker.odoo_runs()
    assert "mirror.gcr.io/library/odoo:18.0" in shell["cmd"] and "shell" in shell["cmd"]
    assert "button_immediate_uninstall" in shell["input"] and "'old_mod'" in shell["input"]
    assert "mirror.gcr.io/library/odoo:19.0" in upgrade["cmd"]


def test_uninstall_that_does_not_take_fails(docker, runner, job):
    docker.on(fed("SELECT coalesce((SELECT state"), stdout="installed\n")
    result = runner.hop(job, ("18.0", "19.0"), [fix("uninstall", "old_mod")], [], [], False)
    assert not result.ok and "installed afterwards" in result.error_tail


def test_bad_module_name_fails_the_fix(docker, runner, job):
    result = runner.hop(job, ("18.0", "19.0"), [fix("rename", "a b;drop")], [], [], False)
    assert not result.ok and "not a module name" in result.error_tail


def test_query_is_read_only(docker, runner, job):
    docker.on(has("psql", "oom_reader"), stdout='[{"n": 3}]\n')
    assert runner.query(job, "work", "SELECT count(*) AS n FROM res_partner;", limit=7) == [
        {"n": 3}
    ]
    (call,) = [c for c in docker.calls if "oom_reader" in c["cmd"]]
    assert "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=60000" in call["cmd"]
    sql = sql_of(call["cmd"])
    assert "LIMIT 7" in sql and "json_agg" in sql and call["input"] is None
    assert call["cmd"][call["cmd"].index("--user") + 1] == "postgres"
    for sql in (
        "DELETE FROM res_partner",
        "SELECT 1; DROP TABLE x",
        "update x set y = 1",
        "VACUUM",
    ):
        with pytest.raises(RunError) as err:
            runner.query(job, "work", sql)
        assert err.value.reason == "not_read_only"
    with pytest.raises(RunError) as err:
        runner.query(job, "snap_0", "SELECT 1")
    assert err.value.reason == "no_such_db"


def test_query_refused_by_postgres(docker, runner, job):
    docker.on(
        has("oom_reader"),
        returncode=1,
        stdout="ERROR:  cannot execute DELETE in a read-only transaction",
    )
    with pytest.raises(RunError) as err:
        runner.query(job, "work", "WITH x AS (DELETE FROM a RETURNING 1) SELECT * FROM x")
    assert err.value.reason == "not_read_only"


def test_manifest_has_odoo_keys(docker, runner, job):
    release = {
        "version": "19.0-20261215",
        "version_info": [19, 0, 0, "final", 0, ""],
        "major_version": "19.0",
    }
    docker.on(has("python3"), stdout=json.dumps(release) + "\n")
    docker.on(fed("server_version_num"), stdout="160009\n")
    docker.on(fed("json_object_agg"), stdout='{"base": "19.0.1.3", "sale": "19.0.1.2"}\n')
    manifest = runner.manifest(job, "19.0")
    keys = [
        "odoo_dump",
        "db_name",
        "version",
        "version_info",
        "major_version",
        "pg_version",
        "modules",
    ]
    assert list(manifest) == keys
    assert manifest["odoo_dump"] == "1" and manifest["pg_version"] == "16.0"
    assert manifest["modules"] == {"base": "19.0.1.3", "sale": "19.0.1.2"}
    assert manifest["version_info"][0] == 19


def test_pack_refuses_another_version(docker, runner, job, tmp_path):
    docker.on(fed("name = 'base'"), stdout="18.0.1.3\n")
    with pytest.raises(RunError) as err:
        runner.pack(job, tmp_path / "out.zip", "19.0")
    assert err.value.reason == "pack_failed"


def test_snapshot_and_rollback(docker, runner, job):
    runner.snapshot(job, 2)
    assert f'CREATE DATABASE "snap_2" {OWN}TEMPLATE "work" {FC}' in docker.psql_inputs()
    (copy,) = [c for c in docker.calls if "sh" in c["cmd"] and "cp -al" in c["cmd"][-1]]
    assert "cp -al /var/lib/odoo/filestore/work /var/lib/odoo/filestore/snap_2" in copy["cmd"][-1]
    docker.on(fed("pg_database"), stdout="postgres\nref\nwork\nsnap_2\n")
    runner.rollback(job, 2)
    assert f'CREATE DATABASE "work" {OWN}TEMPLATE "snap_2" {FC}' in docker.psql_inputs()
    with pytest.raises(RunError) as err:
        runner.rollback(job, 5)
    assert err.value.reason == "snapshot_failed"


def test_cleanup_removes_what_carries_the_label(docker, runner, job):
    docker.on(has("ps", "-aq"), stdout="c1\n")
    docker.on(has("volume", "ls"), stdout="oom-abc123-pg\n")
    runner.cleanup(job)
    assert any(c["cmd"][-1] == "label=oom.job=abc123" for c in docker.docker_calls("ps"))
    removed = {c["cmd"][-1] for c in docker.docker_calls("rm")}
    assert {"c1", "oom-abc123-db", "oom-abc123-odoo"} <= removed
    volumes = {c["cmd"][-1] for c in docker.docker_calls("volume", "rm")}
    assert volumes == {"oom-abc123-pg", "oom-abc123-data"}
    assert docker.docker_calls("network", "rm")


def test_docker_missing(monkeypatch, runner, job):
    def missing(*a, **k):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(RunError) as err:
        runner.cleanup(job)
    assert err.value.reason == "docker_missing"


def test_daemon_down(docker, runner, job):
    docker.on(has("info"), returncode=1, stdout="Cannot connect to the Docker daemon")
    with pytest.raises(RunError) as err:
        runner.cleanup(job)
    assert err.value.reason == "docker_missing"


def test_image_pull_failed(docker, runner):
    docker.on(has("image", "inspect"), returncode=1)
    docker.on(has("pull"), returncode=1, stdout="toomanyrequests")
    with pytest.raises(RunError) as err:
        runner.image("odoo:19.0")
    assert err.value.reason == "image_pull_failed"


def test_image_prefix_is_configurable(docker, tmp_path):
    runner = DockerRunner(cache_dir=tmp_path, image_prefix="registry.example/library/")
    assert runner.image("postgres:16") == "registry.example/library/postgres:16"


def test_openupgrade_needs_a_pinned_commit(tmp_path):
    runner = DockerRunner(cache_dir=tmp_path)
    for hop in (("15.0", "16.0"), ("20.0", "21.0"), ("saas~18.2", "19.0")):
        with pytest.raises(RunError) as err:
            runner.openupgrade(*hop)
        assert err.value.reason == "openupgrade_fetch_failed"


def test_openupgrade_checkout_is_cached(tmp_path, monkeypatch):
    commit = json.loads((DATA_DIR / "18-19.json").read_text())["commit"]
    (tmp_path / f"OpenUpgrade-{commit}").mkdir()
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("no fetch for a cached checkout")
    )
    assert (
        DockerRunner(cache_dir=tmp_path).openupgrade("18.0", "19.0")
        == tmp_path / f"OpenUpgrade-{commit}"
    )


def test_openupgrade_fetch_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **k: subprocess.CompletedProcess(cmd, 128, "", "fatal: unreachable"),
    )
    with pytest.raises(RunError) as err:
        DockerRunner(cache_dir=tmp_path).openupgradelib()
    assert err.value.reason == "openupgrade_fetch_failed"
    assert not (tmp_path / f"openupgradelib-{OPENUPGRADELIB_COMMIT}").exists()


def test_restore_refuses_a_zip_that_is_not_odoo(docker, runner, job, tmp_path):
    bad = tmp_path / "x.zip"
    bad.write_text("no")
    with pytest.raises(RunError) as err:
        runner.restore(job, bad)
    assert err.value.reason == "restore_failed" and "not_a_zip" in err.value.detail


def test_job_network_is_internal(docker, runner, job):
    docker.on(has("inspect", "-f"), stdout="false\n")  # PostgreSQL is not running yet
    docker.on(has("network", "inspect"), returncode=1)
    docker.on(has("pg_isready"), returncode=0)
    runner.start(job)
    (create,) = docker.docker_calls("network", "create")
    assert "--internal" in create["cmd"] and create["cmd"][-1] == "oom-abc123-net"


def test_every_docker_call_has_a_deadline(monkeypatch, runner, job):
    seen = []

    def run(cmd, **kw):
        seen.append(kw.get("timeout"))
        if "slow" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    runner.docker("ps")
    assert seen == [600]
    with pytest.raises(RunError) as err:
        runner.docker("slow", reason="restore_failed")
    assert err.value.reason == "restore_failed" and "within 600 s" in err.value.detail


def test_sql_fix_past_its_deadline_fails_the_hop(docker, runner, job, monkeypatch):
    fake_run = subprocess.run

    def run(cmd, **kw):
        if "UPDATE slow SET x = 1" in cmd:
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return fake_run(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    result = runner.hop(job, ("18.0", "19.0"), [fix("sql", "UPDATE slow SET x = 1")], [], [], False)
    assert not result.ok and "ERROR oom: the SQL ran longer than" in result.error_tail
    assert docker.odoo_runs() == []


def test_snapshot_0_after_restore_is_skipped(docker, runner, job):
    from odoo_open_migrate.runner import docker as docker_mod

    docker_mod._work_is_ref(job, True)  # what restore leaves behind
    runner.snapshot(job, 0)
    assert not any("snap_0" in (s or "") for s in docker.psql_inputs())
    docker.on(fed("pg_database"), stdout="postgres\nref\nwork\n")
    runner.rollback(job, 0)
    assert f'CREATE DATABASE "work" {OWN}TEMPLATE "ref" {FC}' in docker.psql_inputs()
    # Once a hop ran on work, snapshot 0 is a real copy.
    runner.hop(job, ("18.0", "19.0"), [], [], [], False)
    runner.snapshot(job, 0)
    assert f'CREATE DATABASE "snap_0" {OWN}TEMPLATE "work" {FC}' in docker.psql_inputs()


def test_query_timeout_is_named(docker, runner, job):
    docker.on(
        has("oom_reader"),
        returncode=1,
        stdout="ERROR:  canceling statement due to statement timeout",
    )
    with pytest.raises(RunError) as err:
        runner.query(job, "work", "SELECT 1", timeout_ms=1_800_000)
    assert err.value.reason == "query_timeout"
    call = [c for c in docker.calls if "oom_reader" in c["cmd"]][-1]
    assert any(a.endswith("statement_timeout=1800000") for a in call["cmd"])


def test_the_reader_role_is_read_only_by_itself(docker, runner, job):
    docker.on(has("inspect", "-f"), stdout="false\n")  # not running yet: start it
    runner.start(job)
    role = [s for s in docker.psql_inputs() if s and "oom_reader" in s]
    assert role and "ALTER ROLE oom_reader SET default_transaction_read_only = on" in role[-1]


def test_query_output_that_is_not_json_is_query_failed(docker, runner, job):
    docker.on(has("psql", "oom_reader"), stdout="SET\nnot json\n")
    with pytest.raises(RunError) as err:
        runner.query(job, "work", "SELECT 1")
    assert err.value.reason == "query_failed"


def limits_of(cmd):
    return {
        flag: cmd[cmd.index(flag) + 1]
        for flag in ("--pids-limit", "--memory", "--memory-swap", "--cpus", "--security-opt")
        if flag in cmd
    }


def test_job_containers_are_limited(docker, runner, job):
    docker.on(has("inspect", "-f"), stdout="false\n")
    runner.start(job)
    runner.hop(job, ("18.0", "19.0"), [], [], [], True)
    db = next(c["cmd"] for c in docker.calls if "run" in c["cmd"] and "-d" in c["cmd"])
    want = {
        "--pids-limit": "4096",
        "--memory": "12g",
        "--memory-swap": "12g",
        "--cpus": "6",
        "--security-opt": "no-new-privileges",
    }
    assert limits_of(db) == want
    assert limits_of(docker.odoo_runs()[0]["cmd"]) == want
    small = DockerRunner(cache_dir=job / "c", memory="4g", cpus=1.5)
    assert small.limits()[small.limits().index("--cpus") + 1] == "1.5"
    assert "4g" in small.limits()
    docker.on(has("info", "{{.NCPU}}"), stdout="4\n")  # never more than the host has
    host = DockerRunner(cache_dir=job / "c")
    assert host.limits()[host.limits().index("--cpus") + 1] == "4"


def test_a_recipe_leaves_our_own_step_out(docker, runner, job):
    own = deviations.for_hop("18.0 to 19.0")[0]
    post = [fix("skip", own.name, when="post"), fix("sql", "UPDATE c SET d = 2;", when="post")]
    result = runner.hop(job, ("18.0", "19.0"), [], post, [], False)
    assert result.ok, result.error_tail
    assert own.sql() not in docker.psql_inputs() and "UPDATE c SET d = 2;" in docker.psql_inputs()
    assert f"own step {own.name} left out by the recipe" in result.log.read_text()


def test_leaving_a_step_out_leaves_out_both_its_parts(docker, runner, job):
    (own,) = [d for d in deviations.ALL if d.name == "purchase_lock_19"]
    result = runner.hop(job, ("18.0", "19.0"), [], [fix("skip", own.name, when="post")], [], False)
    assert result.ok, result.error_tail
    assert not {own.sql(), own.pre_sql()} & set(docker.psql_inputs())


def test_our_own_steps_run_on_their_hop_only(docker, runner, job):
    assert runner.hop(job, ("17.0", "18.0"), [], [], [], False).ok
    assert deviations.for_hop("18.0 to 19.0")[0].sql() not in docker.psql_inputs()


def test_the_part_before_openupgrade_runs_first_and_a_skip_leaves_both_out(docker, runner, job):
    own = next(d for d in deviations.for_hop("16.0 to 17.0") if d.pre_sql() and d.sql())
    pre = [fix("sql", "UPDATE a SET b = 1;")]
    result = runner.hop(job, ("16.0", "17.0"), pre, [], [], False)
    assert result.ok, result.error_tail
    log = result.log.read_text()
    order = [
        f"own step {own.name}, before",
        "pre fix",
        "oom: openupgrade",
        f"own step {own.name}\n",
    ]
    places = [log.index(words) for words in order]
    assert places == sorted(places)
    inputs = docker.psql_inputs()
    assert inputs.count(own.pre_sql()) == inputs.count(own.sql()) == 1
    docker.calls.clear()
    assert runner.hop(job, ("16.0", "17.0"), [], [fix("skip", own.name, when="post")], [], False).ok
    assert own.pre_sql() not in docker.psql_inputs() and own.sql() not in docker.psql_inputs()
