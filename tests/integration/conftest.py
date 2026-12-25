"""A throwaway PostgreSQL for the tests of our own SQL steps (deviations/)."""

import subprocess
import time
import uuid

import pytest


@pytest.fixture(scope="module")
def server():
    name = f"oom-taxtags-{uuid.uuid4().hex[:8]}"
    image = "mirror.gcr.io/library/postgres:16.16"
    run = ["docker", "run", "-d", "--rm", "--name", name, "--network", "none"]
    subprocess.run([*run, "-e", "POSTGRES_HOST_AUTH_METHOD=trust", image], check=True)
    try:
        for _ in range(60):  # -h: the image's first start listens on the socket only
            ready = ["docker", "exec", name, "pg_isready", "-q", "-h", "127.0.0.1"]
            if subprocess.run(ready).returncode == 0:
                break
            time.sleep(0.5)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-fv", name], capture_output=True)


@pytest.fixture
def sql(server):
    db = f"t{uuid.uuid4().hex[:8]}"

    def run(text, to=db):
        psql = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", to]
        return subprocess.run(
            ["docker", "exec", server, *psql, "--single-transaction", "-c", text],
            capture_output=True,
            text=True,
        )

    subprocess.run(["docker", "exec", server, "createdb", "-U", "postgres", db], check=True)
    return run
