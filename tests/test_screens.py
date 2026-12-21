"""The screens' choices, rendered in node with a stand-in DOM (tests/screens_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
HARNESS = Path(__file__).parent / "screens_harness.js"
HOPS = ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"]

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def render(*jobs, ui=None) -> list[dict]:
    data = json.dumps({"ui": ui or {}, "jobs": list(jobs)})
    done = subprocess.run(
        [NODE, str(HARNESS)], input=data, capture_output=True, text=True, timeout=30, check=True
    )
    return json.loads(done.stdout)


def job(state="failed", reason="", retryable=False, runs=0, **more) -> dict:
    data = {
        "id": "j1", "filename": "acme.zip", "source": "16.0", "edition": "community",
        "target": "19.0", "modules": 3, "state": state, "hops": HOPS, "hop": HOPS[0],
        "done_hops": [], "apps": [], "tries": {}, "chat": [], "ai": False, "proposal": None,
        "retryable": retryable,
        "report": {"hops": [{"hop": HOPS[0], "ok": False, "seconds": 1, "log": "x"}] * runs},
        "error": {"reason": reason, "detail": "it broke", "hop": HOPS[0], "log_tail": "TAIL"}
        if reason else None,
    }  # fmt: skip
    return data | more


def test_try_again_follows_the_servers_retryable():
    shown = render(job(reason="image_pull_failed", retryable=True))[0]
    assert "Try again" in shown["buttons"]
    shown = render(job(reason="worker_restarted", retryable=False))[0]
    assert "Try again" not in shown["buttons"]


def test_no_log_to_download_before_a_hop_ran_only_the_errors_lines():
    shown = render(job(reason="pack_failed"))[0]
    assert not [a for a in shown["links"] if a["text"] == "Download log"]
    assert "TAIL" in shown["text"]
    shown = render(job(reason="pack_failed", runs=1))[0]
    link = next(a for a in shown["links"] if a["text"] == "Download log")
    assert link["href"] == "/api/jobs/j1/log?lines=2000"


def test_the_log_fold_shows_the_newest_run_of_the_hop():
    first = job(state="needs_fix", reason="hop_failed", runs=1)
    again = job(state="needs_fix", reason="hop_failed", runs=2)
    one, two = render(first, again, ui={"folds": {"log": True}})
    assert "LOG 1" in one["text"]
    assert "LOG 2" in two["text"] and "LOG 1" not in two["text"]


def test_a_check_that_did_not_finish_is_not_a_check_that_was_not_run():
    checks = [
        {"n": 1, "name": "Trial balance", "ok": True, "detail": ""},
        {"n": 6, "name": "Users", "ok": None, "detail": "check_timeout"},
        {"n": 9, "name": "Every view renders", "ok": None, "detail": "not run in v1"},
    ]
    shown = render(job(state="done", report={"checks": checks}))[0]["text"]
    assert "1 of 3 checks passed, 1 not finished, 1 not run" in shown
    assert "Took too long to finish" in shown and "Not finished" in shown
    assert "not run in v1" not in shown.lower()


def test_the_ai_rate_limited_has_its_own_words():
    agent = {"busy": False, "reason": "ai_rate_limited", "detail": "the AI is busy"}
    shown = render(job(state="needs_fix", reason="hop_failed", ai=True, report={"agent": agent}))
    assert "The AI is busy right now, so there is no fix yet." in shown[0]["text"]
