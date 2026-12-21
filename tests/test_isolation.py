"""Job containers: capabilities, runtime, the restore's user and roles, schedules, the log cap."""

import io
import json
import subprocess
import sys
import zipfile

import pytest
from fake_docker import FakeDocker, sql_of

from odoo_open_migrate.runner import RunError, dumpguard, fixes, isolation, streams
from odoo_open_migrate.runner.docker import DockerRunner


def has(*words):
    return lambda cmd, inp: all(w in cmd for w in words)


@pytest.fixture
def docker(monkeypatch):
    fake = FakeDocker()
    fake.on(has("inspect", "-f"), stdout="false\n")
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


@pytest.fixture
def job(tmp_path):
    folder = tmp_path / "abc123"
    folder.mkdir()
    return folder


def runner_of(tmp_path, monkeypatch, **kw):
    r = DockerRunner(cache_dir=tmp_path / "cache", **kw)
    monkeypatch.setattr(r, "openupgrade", lambda a, b: tmp_path / "ou")
    monkeypatch.setattr(r, "openupgradelib", lambda: tmp_path / "oulib")
    return r


def caps_of(cmd):
    return [cmd[i + 1] for i, a in enumerate(cmd) if a == "--cap-add"]


def runs(docker):
    return [c["cmd"] for c in docker.calls if c["cmd"][1] == "run"]


def test_every_job_container_drops_its_capabilities_and_runs_under_the_runtime(
    docker, tmp_path, monkeypatch, job
):
    r = runner_of(tmp_path, monkeypatch, runtime="runsc")
    docker.on(has("inspect", "-f", "oom-abc123-db"), stdout="172.20.0.2\n")
    r.start(job)
    r.hop(job, ("18.0", "19.0"), [], [], [], True)
    started = runs(docker)
    assert len(started) == 4  # PostgreSQL (twice: the fake says it is not running), chown, Odoo
    for cmd in started:
        assert cmd[cmd.index("--cap-drop") + 1] == "ALL"
        assert cmd[cmd.index("--runtime") + 1] == "runsc"
        assert "no-new-privileges" in cmd
    db, _, chown, odoo = started
    assert caps_of(db) == list(isolation.DB_CAPS)
    assert caps_of(chown) == list(isolation.CHOWN_CAPS)
    assert caps_of(odoo) == []
    # gVisor's network stack is not answered by Docker's DNS: the name goes in /etc/hosts
    assert odoo[odoo.index("--add-host") + 1] == "oom-abc123-db:172.20.0.2"


def test_without_a_runtime_docker_picks_its_default(docker, tmp_path, monkeypatch, job):
    r = runner_of(tmp_path, monkeypatch)
    r.start(job)
    assert "--runtime" not in runs(docker)[0]


def test_a_runtime_the_daemon_does_not_list_refuses_to_start(docker, tmp_path, monkeypatch):
    docker.on(has("info", "{{json .Runtimes}}"), stdout='{"runc": {"path": "runc"}}\n')
    with pytest.raises(RunError) as err:
        runner_of(tmp_path, monkeypatch, runtime="runsc").check_runtime()
    assert err.value.reason == "runtime_missing"
    docker.on(has("info", "{{json .Runtimes}}"), stdout='{"runc": {}, "runsc": {}}\n')
    runner_of(tmp_path, monkeypatch, runtime="runsc").check_runtime()
    with pytest.raises(RunError) as err:
        DockerRunner(runtime="runsc --privileged")
    assert err.value.reason == "bad_job_runtime"


def test_the_admin_is_reached_over_the_socket_as_postgres(docker, tmp_path, monkeypatch, job):
    r = runner_of(tmp_path, monkeypatch)
    r.start(job)
    db = runs(docker)[0]
    assert "POSTGRES_USER=oom_admin" in db and "POSTGRES_PASSWORD=odoo" not in db
    psqls = [c["cmd"] for c in docker.calls if "psql" in c["cmd"]]
    assert psqls and all(c[c.index("--user") + 1] == "postgres" for c in psqls)
    roles = " ".join(sql_of(c) for c in psqls)
    assert "CREATE ROLE odoo LOGIN PASSWORD 'odoo' NOSUPERUSER NOCREATEDB NOCREATEROLE" in roles


def test_odoo_runs_with_one_process_and_no_cron_thread(docker, tmp_path, monkeypatch, job):
    r = runner_of(tmp_path, monkeypatch)
    r.hop(job, ("18.0", "19.0"), [], [], [], False)
    cmd = docker.odoo_runs()[0]["cmd"]
    assert "--workers=0" in cmd and cmd.count("--max-cron-threads=0") == 1
    assert "--db_user=odoo" in cmd


def test_fixes_run_as_the_owner(docker, tmp_path, monkeypatch, job):
    r = runner_of(tmp_path, monkeypatch)
    r._sql(job, "SELECT 1", io.StringIO())
    (call,) = [c["cmd"] for c in docker.calls if "psql" in c["cmd"]]
    assert call[call.index("-U") + 1] == "odoo" and call[call.index("--user") + 1] == "postgres"


def backup(tmp_path):
    path = tmp_path / "b.zip"
    manifest = {"version": "18.0", "major_version": "18.0", "modules": {"base": "18.0.1.3"}}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("dump.sql", "SELECT 1;\n")
    return path


def test_the_restore_is_guarded_and_runs_as_the_owner(docker, tmp_path, monkeypatch, job):
    seen = {}

    def pipe_in(cmd, source, fh, log, reason, seconds, what="psql"):
        seen["cmd"], seen["data"] = cmd, source.read(1 << 20)
        seen["guard"] = isinstance(source, dumpguard.GuardedDump)

    class Cp:
        stdin = io.BytesIO()

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(streams, "pipe_in", pipe_in)
    monkeypatch.setattr(streams, "popen", lambda *a, **k: Cp())
    monkeypatch.setattr(streams, "tar_filestore", lambda zf, out: None)
    docker.on(has("pg_isready"), returncode=0)
    docker.on(lambda c, i: "count(*)" in (sql_of(c, i) or ""), stdout="3\n")
    docker.on(lambda c, i: "pg_class" in (sql_of(c, i) or ""), stdout="ir_cron\nir_mail_server\n")
    docker.on(
        lambda c, i: "json_build_object" in (sql_of(c, i) or ""), stdout='{"ir_cron": [4, 9]}'
    )
    r = runner_of(tmp_path, monkeypatch)
    r.restore(job, backup(tmp_path))
    cmd = seen["cmd"]
    assert seen["guard"] and seen["data"].startswith(b"\\restrict ")
    assert cmd[cmd.index("--user") + 1] == "postgres" and cmd[cmd.index("-U") + 1] == "odoo"
    inputs = docker.psql_inputs()
    assert "CREATE DATABASE ref OWNER odoo" in inputs
    off = inputs.index(fixes.SCHEDULES_OFF_SQL)
    assert off < next(
        i for i, s in enumerate(inputs) if s and s.startswith('CREATE DATABASE "work"')
    )
    assert json.loads((job / "active_before.json").read_text()) == {"ir_cron": [4, 9]}
    # a production result: exactly those rows back on, in the tables there are now
    docker.on(lambda c, i: "pg_class" in (sql_of(c, i) or ""), stdout="ir_cron\n")
    assert r.reactivate(job) == {"ir_cron": 2}
    assert "UPDATE ir_cron SET active = true WHERE id IN (4, 9);" in docker.psql_inputs()


def test_a_job_restored_before_the_switch_off_has_nothing_to_switch_back_on(
    docker, tmp_path, monkeypatch, job
):
    assert runner_of(tmp_path, monkeypatch).reactivate(job) == {}
    assert not [c for c in docker.calls if "psql" in c["cmd"]]


def test_a_full_disk_does_not_stop_the_log_being_drained():
    class Full(io.BytesIO):
        def write(self, data):
            raise OSError(28, "No space left on device")

    data = b"x" * (5 << 20)
    assert isolation.copy_capped(io.BytesIO(data), Full(), cap=1 << 20, tail=1000) == len(data)


def test_a_real_process_finishes_when_its_log_cannot_be_written(tmp_path):
    class Full(io.BytesIO):
        def write(self, data):
            raise OSError(28, "No space left on device")

        def flush(self):
            pass

    code = "import sys\nfor i in range(300000): print('row', i)"  # far more than a pipe holds
    proc = isolation.run_capped([sys.executable, "-c", code], Full(), timeout=60)
    assert proc.returncode == 0


def test_the_superuser_never_queries_a_job_database(tmp_path):
    r = DockerRunner(cache_dir=tmp_path)
    for db in ("ref", "work", "snap_1"):
        with pytest.raises(ValueError):
            r.psql(tmp_path / "abc123", db, "SELECT 1", reason="x")


def test_every_job_database_query_runs_as_the_owner(docker, tmp_path, monkeypatch, job):
    r = runner_of(tmp_path, monkeypatch)
    docker.on(has("pg_class"), stdout="")
    r._tables(job, "ref")
    r._state(job, "sale")
    r.reactivate(job)
    users = [c["cmd"][c["cmd"].index("-U") + 1] for c in docker.calls if "psql" in c["cmd"]]
    assert users and set(users) == {"odoo"}


def test_a_job_from_an_older_version_is_named(docker, tmp_path, monkeypatch, job):
    docker.on(has("inspect", "-f"), stdout="true\n")
    docker.on(has("-U", "oom_admin", "SELECT 1"), returncode=2)
    real = docker.run

    def run(cmd, **kw):
        proc = real(cmd, **kw)
        if "oom_admin" in cmd and "SELECT 1" in cmd:
            proc.stderr = 'psql: error: FATAL:  role "oom_admin" does not exist'
        return proc

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RunError) as err:
        runner_of(tmp_path, monkeypatch).start(job)
    assert (
        err.value.reason == "job_from_older_version"
        and "Start the upgrade again" in err.value.detail
    )


def test_psqls_own_refusal_is_a_meta_command(tmp_path):
    log = tmp_path / "x.log"
    say = "echo 'backslash commands are restricted; only \\unrestrict is allowed'; exit 3"
    with log.open("w") as fh, pytest.raises(RunError) as err:
        streams.pipe_in(["sh", "-c", say], io.BytesIO(b""), fh, log, "restore_failed", 30)
    assert err.value.reason == "dump_meta_command"


def test_the_log_keeps_its_start_and_its_end():
    out = io.BytesIO()
    data = b"".join(b"line %d\n" % i for i in range(100_000))
    assert isolation.copy_capped(io.BytesIO(data), out, cap=1000, tail=500) == len(data)
    text = out.getvalue()
    assert text.startswith(data[:1000]) and text.endswith(data[-500:])
    assert b"bytes of output left out here" in text and len(text) < 1600
    small = io.BytesIO()
    isolation.copy_capped(io.BytesIO(b"short\n"), small, cap=1000)
    assert small.getvalue() == b"short\n"


def test_a_real_process_writes_into_the_capped_log(tmp_path, monkeypatch):
    monkeypatch.undo()
    log = tmp_path / "x.log"
    code = "import sys\nfor i in range(200000): print('row', i)\nprint('ERROR the end')"
    with log.open("w") as fh:
        fh.write("=== oom: step\n")
        proc = isolation.run_capped([sys.executable, "-c", code], fh, cap=10_000, timeout=60)
    text = log.read_text()
    assert proc.returncode == 0 and text.startswith("=== oom: step\nrow 0\n")
    assert text.rstrip().endswith("ERROR the end") and log.stat().st_size < 10_000 + (5 << 20)


def test_the_admin_makes_only_the_extensions_it_is_allowed(tmp_path):
    with pytest.raises(ValueError):
        DockerRunner(cache_dir=tmp_path).admin_extension(tmp_path / "abc123", "ref", "dblink")
