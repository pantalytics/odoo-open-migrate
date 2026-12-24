"""The whole loop, for real (docs/plan.md 7, done 3).

An 18.0 demo backup carries a trigger that blocks every module update, the
kind of thing a customer's database holds. Through the pipeline with the
Docker runner: upload, target 19.0, start. The hop fails and the job stops at
`needs_fix`. The agent reads the real log and queries the real copy (its model
is scripted here, so no AI key is needed), and proposes dropping the trigger.
After a yes the hop runs again from its snapshot and the job ends `done` with
a 19.0 zip.

    OOM_DOCKER=1 pytest -m docker -s tests/integration/test_docker_flow.py
"""

import os
import secrets
import time
from types import SimpleNamespace as NS

import pytest

from odoo_open_migrate import backup
from odoo_open_migrate.agent import Agent
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.resultsteps import problems
from odoo_open_migrate.runner.docker import DockerRunner

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="set OOM_DOCKER=1 to run"),
]

BLOCKER = """\
env.cr.execute('''
CREATE FUNCTION oom_block() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'blocked by a customer trigger'; END $$;
CREATE TRIGGER oom_block BEFORE UPDATE ON ir_module_module
FOR EACH ROW WHEN (NEW.latest_version IS DISTINCT FROM OLD.latest_version)
EXECUTE FUNCTION oom_block();
''')
env.cr.commit()
print('OOM blocker in place')
"""

HOP = "18.0 to 19.0"
DROP = "DROP TRIGGER oom_block ON ir_module_module; DROP FUNCTION oom_block();"


class ScriptedModel:
    """Stands in for the model: reads the log, looks for triggers, proposes the drop.

    Everything it calls goes to the real runner through the agent's tools.
    """

    def __init__(self):
        self.seen: list[str] = []
        self.messages = self
        self.turn = 0

    def create(self, **kwargs):
        self.turn += 1
        usage = NS(
            input_tokens=2000,
            output_tokens=200,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        last = kwargs["messages"][-1]["content"]
        if isinstance(last, list):
            self.seen += [str(b.get("content", "")) for b in last if isinstance(b, dict)]
        if self.turn == 1:
            block = NS(type="tool_use", id="t1", name="read_log", input={"hop": HOP, "lines": 120})
        elif self.turn == 2:
            sql = (
                "SELECT tgname FROM pg_trigger WHERE tgrelid = 'ir_module_module'::regclass "
                "AND NOT tgisinternal LIMIT 5"
            )
            block = NS(type="tool_use", id="t2", name="query", input={"db": "work", "sql": sql})
        else:
            args = {
                "hop": HOP,
                "when": "pre",
                "kind": "sql",
                "body": DROP,
                "why": "A trigger on the module table stops every update.",
            }
            block = NS(type="tool_use", id="t3", name="propose_fix", input=args)
        return NS(content=[block], stop_reason="tool_use", usage=usage)


def test_broken_hop_fixed_after_a_yes(tmp_path):
    runner = DockerRunner(runtime=os.environ.get("OOM_JOB_RUNTIME", ""))
    seed = tmp_path / f"seed{secrets.token_hex(3)}"
    seed.mkdir()
    source = tmp_path / "blocked-18.zip"
    t0 = time.monotonic()
    try:
        runner.make_demo(seed, "18.0", ["base", "sale_management"], script=BLOCKER)
        runner.pack(seed, source, "18.0")
    finally:
        runner.cleanup(seed)
    print(f"\n--- demo backup with the blocker: {time.monotonic() - t0:.0f} s")

    model = ScriptedModel()
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), runner, Agent(client=model))
    job = pipeline.upload("blocked-18.zip", source.read_bytes())
    assert job.state == "uploaded", job
    job = pipeline.set_target(job.id, "19.0")
    assert job.state == "ready", job.apps
    try:
        pipeline.start(job.id)
        job = pipeline.wait(job.id, timeout=1800)
        print(f"--- first run: {job.state} at {job.hop}: {job.error and job.error.reason}")
        assert job.state == "needs_fix"
        assert "blocked by a customer trigger" in pipeline.read_log(job.id)
        assert any("oom_block" in s for s in model.seen), "the agent saw the trigger"
        proposal = pipeline.view(job.id)["proposal"]
        assert proposal and proposal["body"] == DROP and not proposal["approved"]
        print(f"--- proposal: {proposal['why']}")

        t1 = time.monotonic()
        pipeline.approve(job.id, proposal["id"])
        job = pipeline.wait(job.id, timeout=1800)
        print(f"--- after the yes: {job.state} in {time.monotonic() - t1:.0f} s")
        assert job.state == "done", (job.error, problems(job.report.get("checks", [])))
        for check in job.report.get("checks", []):
            print(f"{check['n']:>3} {check['ok']!s:5} {check['name']}: {check['detail'][:110]}")
        result = backup.read(pipeline.result(job.id))
        assert (result.major, result.edition) == (19, "community")
        assert job.ai_cost_eur > 0
    finally:
        runner.cleanup(pipeline.job_dir(job.id))
