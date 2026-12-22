"""`serve` as a container runs it: settings from the environment, /version, the mount check."""

import subprocess
from pathlib import Path

import pytest
from engine_fakes import Agent, install
from fake_docker import FakeDocker
from fastapi.testclient import TestClient

from odoo_open_migrate.__main__ import main
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.docker import DockerRunner
from odoo_open_migrate.runner.dockerbase import MIRROR
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.serveconf import AI_CAP_EUR, ConfigError, ServeConfig
from odoo_open_migrate.server.api import create_app

SHA = "0123456789abcdef0123456789abcdef01234567"
VARS = (
    "OOM_CACHE_DIR",
    "OOM_IMAGE_PREFIX",
    "OOM_AI_CAP_EUR",
    "OOM_TRUSTED_PROXIES",
    "OOM_GIT_SHA",
    "OOM_JOB_MEMORY",
    "OOM_JOB_CPUS",
    "OOM_SUPPORT_URL",
    "OOM_SOURCE_URL",
    "OOM_JOB_RUNTIME",
)


# -- the settings ------------------------------------------------------------------------


def test_nothing_set_is_the_defaults():
    conf = ServeConfig.from_env({})
    assert conf == ServeConfig(None, MIRROR, AI_CAP_EUR, [], None)
    assert (conf.job_memory, conf.job_cpus, conf.job_runtime) == ("12g", 6.0, "")


def test_every_setting_is_read():
    conf = ServeConfig.from_env(
        {
            "OOM_CACHE_DIR": "/var/lib/oom/cache",
            "OOM_IMAGE_PREFIX": "registry.example.com:5000/odoo-mirror/",
            "OOM_AI_CAP_EUR": "12.5",
            "OOM_TRUSTED_PROXIES": "172.18.0.0/16, 10.0.0.7 ,::1",
            "OOM_GIT_SHA": SHA.upper(),
            "OOM_JOB_MEMORY": "24G",
            "OOM_JOB_CPUS": "3.5",
            "OOM_SUPPORT_URL": "mailto:help@example.com",
            "OOM_JOB_RUNTIME": "runsc",
            "OOM_SOURCE_URL": "https://git.example.com/fork",
        }
    )
    assert conf.job_runtime == "runsc"
    assert conf.source_url == "https://git.example.com/fork"
    assert conf.support_url == "mailto:help@example.com"
    assert (conf.job_memory, conf.job_cpus) == ("24g", 3.5)
    assert conf.cache_dir == Path("/var/lib/oom/cache")
    assert conf.image_prefix == "registry.example.com:5000/odoo-mirror"
    assert conf.ai_cap_eur == 12.5
    assert conf.trusted_proxies == ["172.18.0.0/16", "10.0.0.7/32", "::1/128"]
    assert conf.commit == SHA


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("OOM_CACHE_DIR", "cache", "bad_cache_dir"),
        ("OOM_IMAGE_PREFIX", "Mirror.GCR.io/library", "bad_image_prefix"),
        ("OOM_IMAGE_PREFIX", "https://mirror.gcr.io", "bad_image_prefix"),
        ("OOM_IMAGE_PREFIX", "a b", "bad_image_prefix"),
        ("OOM_AI_CAP_EUR", "lots", "bad_ai_cap"),
        ("OOM_AI_CAP_EUR", "0", "bad_ai_cap"),
        ("OOM_AI_CAP_EUR", "-5", "bad_ai_cap"),
        ("OOM_AI_CAP_EUR", "inf", "bad_ai_cap"),
        ("OOM_AI_CAP_EUR", "nan", "bad_ai_cap"),
        ("OOM_TRUSTED_PROXIES", "*", "bad_trusted_proxies"),
        ("OOM_TRUSTED_PROXIES", "caddy", "bad_trusted_proxies"),
        ("OOM_TRUSTED_PROXIES", "10.0.0.1/8", "bad_trusted_proxies"),
        ("OOM_GIT_SHA", "main", "bad_git_sha"),
        ("OOM_JOB_MEMORY", "lots", "bad_job_memory"),
        ("OOM_JOB_MEMORY", "12", "bad_job_memory"),
        ("OOM_JOB_MEMORY", "0g", "bad_job_memory"),
        ("OOM_JOB_MEMORY", "100m", "bad_job_memory"),
        ("OOM_JOB_CPUS", "0", "bad_job_cpus"),
        ("OOM_JOB_CPUS", "all", "bad_job_cpus"),
        ("OOM_JOB_CPUS", "inf", "bad_job_cpus"),
        ("OOM_JOB_RUNTIME", "runsc --privileged", "bad_job_runtime"),
        ("OOM_JOB_RUNTIME", "../runsc", "bad_job_runtime"),
        ("OOM_SUPPORT_URL", "http://help.example.com", "bad_support_url"),
        ("OOM_SUPPORT_URL", "javascript:alert(1)", "bad_support_url"),
        ("OOM_SUPPORT_URL", "mailto:nobody", "bad_support_url"),
        ("OOM_SOURCE_URL", "javascript:alert(1)", "bad_source_url"),
        ("OOM_SOURCE_URL", "http://git.example.com", "bad_source_url"),
    ],
)
def test_a_value_that_does_not_fit_is_named(name, value, reason):
    with pytest.raises(ConfigError) as exc:
        ServeConfig.from_env({name: value})
    assert exc.value.reason == reason
    assert name in exc.value.detail


@pytest.fixture
def clean_env(monkeypatch):
    for name in (*VARS, "OOM_OIDC_ISSUER", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_serve_refuses_a_bad_setting_before_it_listens(clean_env, capsys):
    clean_env.setenv("OOM_AI_CAP_EUR", "free")
    assert main(["serve", "--fake"]) == 2
    assert "Refused (bad_ai_cap)" in capsys.readouterr().err


def run_serve(monkeypatch, argv):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    assert main(["serve", *argv]) == 0
    return seen


def test_forwarded_headers_count_only_from_the_trusted_proxies(clean_env, tmp_path):
    seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert seen["proxy_headers"] is False

    clean_env.setenv("OOM_TRUSTED_PROXIES", "172.18.0.0/16")
    seen = run_serve(clean_env, ["--fake", "--jobs", str(tmp_path)])
    assert (seen["proxy_headers"], seen["forwarded_allow_ips"]) == (True, ["172.18.0.0/16"])


def test_serve_hands_the_settings_to_the_runner_and_the_ai(clean_env, tmp_path):
    from odoo_open_migrate.runner import docker as docker_mod

    made = {}

    class Runner(DockerRunner):
        def __init__(self, **kw):
            made.update(kw)
            super().__init__(**kw)

        def check_docker(self):
            pass

        def check_mounts(self, *folders):
            made["mounts"] = folders

    clean_env.setattr(docker_mod, "DockerRunner", Runner)
    clean_env.setenv("OOM_CACHE_DIR", str(tmp_path / "cache"))
    clean_env.setenv("OOM_IMAGE_PREFIX", "registry.example.com/mirror")
    clean_env.setenv("OOM_AI_CAP_EUR", "7")
    clean_env.setenv("OOM_GIT_SHA", SHA)
    clean_env.setenv("OOM_JOB_MEMORY", "8g")
    clean_env.setenv("OOM_JOB_CPUS", "2")
    clean_env.setenv("OOM_SUPPORT_URL", "https://help.example.com/migrate")
    clean_env.setenv("OOM_SOURCE_URL", "https://git.example.com/fork")
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-test")
    seen = run_serve(clean_env, ["--jobs", str(tmp_path / "jobs")])
    assert made["cache_dir"] == tmp_path / "cache"
    assert made["image_prefix"] == "registry.example.com/mirror"
    assert (made["memory"], made["cpus"]) == ("8g", 2.0)
    assert made["mounts"] == (tmp_path / "jobs", tmp_path / "cache")
    pipeline = seen["app"].state.pipeline
    assert pipeline.agent.cap_eur == 7.0
    assert TestClient(seen["app"]).get("/version").json()["commit"] == SHA
    health = TestClient(seen["app"]).get("/api/health").json()
    assert health["support_url"] == "https://help.example.com/migrate"
    assert health["source_url"] == "https://git.example.com/fork"


# -- /version ---------------------------------------------------------------------------


def test_version_says_the_release_and_the_commit(tmp_path, monkeypatch):
    install(monkeypatch)
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())
    with TestClient(create_app(pipeline, commit=SHA)) as c:
        assert c.get("/version").json() == {"version": "0.1.0", "commit": SHA}
    with TestClient(create_app(pipeline)) as c:
        assert c.get("/version").json()["commit"] is None


# -- the mount check --------------------------------------------------------------------


@pytest.fixture
def docker(monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


def echo_probe(cmd, _input):
    """The daemon reads the probe from the folder the -v names: the same disk here."""
    host = cmd[cmd.index("--mount") + 1].split(",")[1].removeprefix("source=")
    return (Path(host) / ".oom-mount-probe").read_text() + "\n"


def test_the_daemon_sees_the_folders_at_the_same_path(docker, tmp_path):
    docker.on(lambda cmd, inp: "/probe/.oom-mount-probe" in cmd, stdout=echo_probe)
    DockerRunner().check_mounts(tmp_path / "jobs", tmp_path / "cache")
    runs = docker.docker_calls("run")
    assert [r["cmd"][r["cmd"].index("--mount") + 1] for r in runs] == [
        f"type=bind,source={tmp_path / 'jobs'},target=/probe,readonly",
        f"type=bind,source={tmp_path / 'cache'},target=/probe,readonly",
    ]
    assert all("--network" in r["cmd"] and "none" in r["cmd"] for r in runs)
    assert not list((tmp_path / "jobs").iterdir())


@pytest.mark.parametrize(("rc", "out"), [(0, "\n"), (1, "")])
def test_a_folder_the_daemon_sees_elsewhere_is_mount_mismatch(docker, tmp_path, rc, out):
    docker.on(lambda cmd, inp: "/probe/.oom-mount-probe" in cmd, returncode=rc, stdout=out)
    with pytest.raises(RunError) as exc:
        DockerRunner().check_mounts(tmp_path / "jobs")
    assert exc.value.reason == "mount_mismatch"
    assert str(tmp_path / "jobs") in exc.value.detail
    assert not (tmp_path / "jobs" / ".oom-mount-probe").exists()
