"""The read-only guard against a real PostgreSQL 16, in a throwaway container.

Runs only with OOM_DOCKER=1 and a Docker daemon; about twenty seconds.

    OOM_DOCKER=1 pytest -m docker -q tests/integration/test_readonly_pg.py
"""

import os
import secrets

import pytest

from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import READER

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

# name'\' is a typed literal holding one backslash. Read as E'\'' it hid
# everything up to the quote in the last comment. Before the fix PostgreSQL 16
# ran all five statements, the temporary table made in a transaction that was
# no longer read-only, and psql printed the count, 1, after the first answer.
PAYLOAD = (
    "SELECT name'\\') AS a) AS oom_r; SET default_transaction_read_only TO off; COMMIT; "
    "CREATE TEMP TABLE oom_pwned AS SELECT 1 AS a; "
    "SELECT * FROM (SELECT * FROM (SELECT count(*) AS b FROM oom_pwned -- '\n"
)


@pytest.fixture
def job(tmp_path):
    runner = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    folder = tmp_path / f"ro{secrets.token_hex(3)}"
    folder.mkdir()
    runner.start(folder)
    runner.psql(folder, "postgres", "CREATE DATABASE work", reason="t", single=False)
    yield runner, folder
    runner.cleanup(folder)


def test_the_payload_is_refused_and_the_role_reads_only(job):
    runner, folder = job
    # PostgreSQL reads the typed literal as the lexer now does: one backslash.
    assert runner.query(folder, "work", "SELECT name'\\' AS a") == [{"a": "\\"}]
    with pytest.raises(RunError) as err:
        runner.query(folder, "work", PAYLOAD)
    assert err.value.reason == "not_read_only"
    # Without the connection's PGOPTIONS the role itself starts read-only transactions.
    proc = runner.exec(
        folder,
        *("psql", "-X", "-At", "-U", READER, "-d", "work"),
        *("-c", "SHOW default_transaction_read_only"),
        user="postgres",
        check=False,
    )
    assert proc.stdout.strip() == "on"
