"""What a job may take from the worker: the bytes of a query, the disk's last room, and what
it can reach on the host."""

import sys
import tracemalloc

import pytest
from fake_docker import has

from odoo_open_migrate.runner import RunError, isolation

GATEWAY = "com.docker.network.bridge.gateway_mode_"


def out(code: str, cap: int = 1000):
    return isolation.run_read([sys.executable, "-c", code], cap)


def test_an_answer_over_the_cap_is_never_held():
    tracemalloc.start()
    try:
        with pytest.raises(RunError) as err:
            out("import sys\nfor _ in range(64): sys.stdout.write('x' * (1 << 20))")
        assert tracemalloc.get_traced_memory()[1] < 8 << 20
    finally:
        tracemalloc.stop()
    assert err.value.reason == "query_too_big"


def test_an_error_that_quotes_a_huge_value_is_not_held_either():
    code = "import sys\nsys.stderr.write('ERROR:  bad' + 'x' * (32 << 20))\nsys.exit(3)"
    said = out(code)
    assert said.returncode == 3 and said.stderr.startswith("ERROR:  bad")
    assert len(said.stderr) == isolation.ERROR_BYTES


def test_an_answer_that_fits_comes_whole():
    assert out("print('é' * 499, end='')").stdout == "é" * 499  # 998 bytes


def test_a_query_that_a_person_asks_has_a_small_cap(docker, runner, job):
    docker.on(has("oom_reader"), stdout='[{"a": "' + "x" * (2 << 20) + '"}]')
    assert len(runner.query(job, "work", "SELECT 1")[0]["a"]) == 2 << 20  # a check of ours
    with pytest.raises(RunError) as err:
        runner.query(job, "work", "SELECT 1", max_bytes=1 << 20)
    assert err.value.reason == "query_too_big" and "1024 KiB" in err.value.detail


def network(docker, runner, job, version):
    docker.on(has("version"), stdout=f"{version}\n")
    docker.on(has("inspect", "-f"), stdout="false\n")
    docker.on(has("network", "inspect"), returncode=1)
    runner.start(job)
    (create,) = docker.docker_calls("network", "create")
    return create["cmd"]


def test_the_host_has_no_address_on_a_jobs_network(docker, runner, job):
    cmd = network(docker, runner, job, "29.10.1")
    assert "--internal" in cmd
    for ip in ("ipv4", "ipv6"):
        assert cmd[cmd.index(f"{GATEWAY}{ip}=isolated") - 1] == "-o"
    assert runner.network_warning() == ""


@pytest.mark.parametrize("version", ["27.5.1", ""])
def test_a_docker_that_cannot_do_that_is_said_at_startup(docker, runner, job, version):
    cmd = network(docker, runner, job, version)
    assert "--internal" in cmd and not any(GATEWAY in a for a in cmd)
    warning = runner.network_warning()
    assert warning.startswith("WARNING") and "docs/deploy.md" in warning
