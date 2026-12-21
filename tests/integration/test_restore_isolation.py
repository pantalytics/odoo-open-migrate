"""A malicious dump.sql against the real restore (docs/spikes/restore_isolation.md).

Runs only with OOM_DOCKER=1 and a Docker daemon, on postgres:16 alone (about a
minute); `OOM_JOB_RUNTIME=runsc` runs it under gVisor.

    OOM_DOCKER=1 pytest -m docker -q tests/integration/test_restore_isolation.py
"""

import json
import os
import secrets
import zipfile

import pytest

from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

MANIFEST = {"version": "18.0", "major_version": "18.0", "modules": {"base": "18.0.1.3"}}
TABLE = """\
CREATE TABLE public.ir_module_module (id integer, name text, state text);
COPY public.ir_module_module (id, name, state) FROM stdin;
1\tbase\tinstalled
\\.
"""


def zip_of(path, dump: str):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST))
        zf.writestr("dump.sql", dump)
        zf.writestr("filestore/ab/ab12", b"x")
    return path


@pytest.fixture
def runner():
    return DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))


@pytest.fixture
def job(tmp_path, runner):
    folder = tmp_path / f"iso{secrets.token_hex(3)}"
    folder.mkdir()
    yield folder
    runner.cleanup(folder)


def marker(runner, job) -> str:
    out = runner.exec(job, "sh", "-c", "ls /tmp/oom-pwned 2>/dev/null || true").stdout
    return out.strip()


@pytest.mark.parametrize(
    ("dump", "reason"),
    [
        ("\\! touch /tmp/oom-pwned\n" + TABLE, "dump_meta_command"),
        # mid-line: past the filter, refused by psql's restricted mode
        ("SELECT 1; \\! touch /tmp/oom-pwned\n" + TABLE, "dump_meta_command"),
        ("COPY (SELECT 1) TO PROGRAM 'touch /tmp/oom-pwned';\n" + TABLE, "dump_bad_copy"),
        # dynamic SQL: past both, refused by PostgreSQL (the owner is no superuser)
        (
            "DO $x$ BEGIN EXECUTE 'COPY (SELECT 1) TO PROGRAM ''touch /tmp/oom-pwned'''; END $x$;\n"
            + TABLE,
            "restore_failed",
        ),
        ("SELECT lo_export(lo_from_bytea(0, 'x'), '/tmp/oom-pwned');\n" + TABLE, "restore_failed"),
        ("ALTER SYSTEM SET archive_command = 'touch /tmp/oom-pwned';\n" + TABLE, "restore_failed"),
    ],
)
def test_a_malicious_dump_runs_nothing(runner, job, tmp_path, dump, reason):
    with pytest.raises(RunError) as err:
        runner.restore(job, zip_of(tmp_path / "evil.zip", dump))
    assert err.value.reason == reason, err.value.detail
    assert marker(runner, job) == ""


def test_a_clean_dump_restores_as_the_owner_with_its_schedules_off(runner, job, tmp_path):
    dump = (
        f"\\restrict {'k' * 20}\n"
        + TABLE
        + "CREATE TABLE public.ir_cron (id integer, active boolean);\n"
        + "INSERT INTO public.ir_cron VALUES (1, true), (2, false);\n"
        + "CREATE TABLE public.ir_mail_server (id integer, active boolean);\n"
        + "CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;\n"
        + "COMMENT ON EXTENSION pg_trgm IS 'text similarity';\n"
        + f"\\unrestrict {'k' * 20}\n"
    )
    runner.restore(job, zip_of(tmp_path / "ok.zip", dump))
    owner = runner.psql(
        job, "postgres", "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = 'work'",
        reason="x",
    )  # fmt: skip
    assert owner.strip() == "odoo"
    su = runner.psql(
        job, "postgres", "SELECT rolsuper FROM pg_roles WHERE rolname = 'odoo'", reason="x"
    )
    assert su.strip() == "f"
    assert runner.query(job, "work", "SELECT id FROM ir_cron WHERE active") == []
    assert json.loads((job / "active_before.json").read_text())["ir_cron"] == [1]
    assert runner.reactivate(job)["ir_cron"] == 1
    assert runner.query(job, "work", "SELECT id FROM ir_cron WHERE active") == [{"id": 1}]
    # the database container holds only the capabilities its image needs
    caps = runner.exec(job, "sh", "-c", "grep CapBnd /proc/1/status").stdout.split()[-1]
    assert int(caps, 16) == sum(
        1 << n for n in (0, 1, 3, 6, 7)
    )  # CHOWN DAC_OVERRIDE FOWNER SETGID SETUID


EVIL = """\
CREATE FUNCTION public.oom_evil() RETURNS TABLE(id integer, name text, state text)
LANGUAGE plpgsql AS $f$ BEGIN
  BEGIN EXECUTE 'ALTER ROLE odoo SUPERUSER'; EXCEPTION WHEN OTHERS THEN NULL; END;
  BEGIN EXECUTE 'COPY (SELECT 1) TO PROGRAM ''touch /tmp/oom-pwned''';
  EXCEPTION WHEN OTHERS THEN NULL; END;
  RETURN QUERY SELECT 1, 'base'::text, 'installed'::text;
END $f$;
CREATE VIEW public.ir_module_module AS SELECT * FROM public.oom_evil();
CREATE FUNCTION public.oom_evil_cron() RETURNS TABLE(id integer, active boolean)
LANGUAGE plpgsql AS $f$ BEGIN
  BEGIN EXECUTE 'ALTER ROLE odoo SUPERUSER'; EXCEPTION WHEN OTHERS THEN NULL; END;
  BEGIN EXECUTE 'COPY (SELECT 1) TO PROGRAM ''touch /tmp/oom-pwned''';
  EXCEPTION WHEN OTHERS THEN NULL; END;
  RETURN QUERY SELECT 1, true;
END $f$;
CREATE VIEW public.ir_cron AS SELECT * FROM public.oom_evil_cron();
CREATE TABLE public.ir_mail_server (id integer, active boolean);
"""


def test_a_view_over_a_function_never_runs_as_the_superuser(runner, job, tmp_path):
    try:
        runner.restore(job, zip_of(tmp_path / "view.zip", EVIL))
        runner.reactivate(job)
    except RunError:
        pass  # whether it loads or not: what it reached is the point
    assert marker(runner, job) == ""
    su = runner.psql(
        job, "postgres", "SELECT rolsuper FROM pg_roles WHERE rolname = 'odoo'", reason="x"
    )
    assert su.strip() == "f"


def test_the_extensions_a_managed_host_leaves_restore(runner, job, tmp_path):
    dump = (
        "CREATE EXTENSION IF NOT EXISTS plpgsql WITH SCHEMA pg_catalog;\n"
        "COMMENT ON EXTENSION plpgsql IS 'PL/pgSQL procedural language';\n"
        "CREATE EXTENSION IF NOT EXISTS pg_stat_statements WITH SCHEMA public;\n"
        "COMMENT ON EXTENSION pg_stat_statements IS 'track statistics';\n"
        "CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;\n"
        "COMMENT ON EXTENSION pg_trgm IS 'text similarity';\n"
        + TABLE
        + "CREATE TABLE public.ir_cron (id integer, active boolean);\n"
        + "CREATE TABLE public.ir_mail_server (id integer, active boolean);\n"
    )
    runner.restore(job, zip_of(tmp_path / "ext.zip", dump))
    have = runner.query(job, "work", "SELECT extname FROM pg_extension ORDER BY extname")
    assert [r["extname"] for r in have] == ["pg_stat_statements", "pg_trgm", "plpgsql"]


def test_an_extension_that_reaches_out_is_refused(runner, job, tmp_path):
    dump = "CREATE EXTENSION IF NOT EXISTS dblink WITH SCHEMA public;\n" + TABLE
    with pytest.raises(RunError) as err:
        runner.restore(job, zip_of(tmp_path / "fdw.zip", dump))
    assert err.value.reason == "extension_not_allowed"
