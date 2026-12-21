"""The pipeline's steps that involve the agent: its proposal and the chat.

The agent works on a copy of the job read before it started (its calls take
seconds); what it adds there (its cost, its chat turns, its tool calls, a
fix) is copied onto the saved job under the job's lock. `Pipeline` mixes
this in.

Every tool call the agent makes is logged on the job in
`report.agent.calls`: `{tool, sql or hop, is_error}`, never the rows.

A proposal that comes back after the job moved on (another state, hop or
number of tries than when the agent started) is dropped: it was for a
failure that is not the one the job is at.
"""

from typing import TYPE_CHECKING

from .job import Job, PipelineError
from .recipe import BadFix, Fix, Recipe

if TYPE_CHECKING:
    from .pipeline import Pipeline

MAX_CALLS = 500  # the tool calls kept on one job


def calls(job: Job) -> list[dict]:
    return list((job.report.get("agent") or {}).get("calls") or [])


def uninstalls_last(recipe: Recipe, hop: str) -> None:
    """The person's uninstalls (apps left out) run after the other pre fixes of `hop`.

    An uninstall can need a fix the agent finds later (a column the module's
    uninstall reads); `Recipe.for_hop` keeps the order fixes were added, so
    they move to the end.
    """

    def left_out(f: Fix) -> bool:
        return f.by == "person" and f.kind == "uninstall" and f.hop == hop and f.when == "pre"

    recipe.fixes = [f for f in recipe.fixes if not left_out(f)] + [
        f for f in recipe.fixes if left_out(f)
    ]


class JobTools:
    """What the agent may do on one job (agent.AgentTools): read, never write."""

    def __init__(self, pipeline: "Pipeline", job_id: str):
        self.pipeline = pipeline
        self.job_id = job_id

    def read_log(self, hop: str, lines: int = 200) -> str:
        return self.pipeline.read_log(self.job_id, hop, lines)

    def query(self, db: str, sql: str) -> list[dict]:
        return self.pipeline.query(self.job_id, db, sql)

    def recipe(self) -> Recipe:
        return self.pipeline.store.recipe(self.job_id)


class AgentSteps:
    """Mixed into `Pipeline`; uses its `store`, `agent` and `lock`."""

    @staticmethod
    def _agent_state(job: Job, **fields) -> None:
        """Set `report.agent`, keeping its log of tool calls."""
        job.report["agent"] = {**fields, "calls": calls(job)}

    def _save_recipe(self, job: Job, recipe: Recipe) -> None:
        if job.hops:
            uninstalls_last(recipe, job.hops[0])
        self.store.save_recipe(job.id, recipe)

    def _keep(self, job_id: str, seen: Job, chat_from: int, cost_from: float, calls_from: int):
        """Copy what the agent did on its own copy of the job onto the saved one.

        What it adds is its cost, its chat turns and its tool calls. Call under
        the job's lock.
        """
        job = self.store.get(job_id)
        job.ai_cost_eur = round(job.ai_cost_eur + seen.ai_cost_eur - cost_from, 6)
        job.chat = [*job.chat, *seen.chat[chat_from:]]
        new = calls(seen)[calls_from:]
        if new:
            agent = dict(job.report.get("agent") or {"busy": False})
            agent["calls"] = (calls(job) + new)[-MAX_CALLS:]
            job.report["agent"] = agent
        return job

    def _add_agent_fix(self, job: Job, fix: Fix) -> Fix:
        """The agent's fix into the recipe, for the hop the job is at. Under the lock."""
        fix.hop = job.hop
        fix.by = "agent"
        recipe = self.store.recipe(job.id)
        recipe.propose(fix)
        self._save_recipe(job, recipe)
        return fix

    @staticmethod
    def _mark(job: Job) -> tuple:
        return (job.state, job.hop, dict(job.tries))

    def _propose(self, job_id: str) -> None:
        outcome: dict = {"busy": False}
        seen = self.store.get(job_id)
        mark = self._mark(seen)
        chat_from, cost_from, calls_from = len(seen.chat), seen.ai_cost_eur, len(calls(seen))
        fix = None
        try:
            fix = self.agent.propose(seen, JobTools(self, job_id))
        except BadFix as exc:
            outcome |= {"reason": exc.reason, "detail": exc.detail}
        except Exception as exc:  # the agent failing leaves the job paused, not broken
            reason = getattr(exc, "reason", "agent_error")
            outcome |= {"reason": reason, "detail": getattr(exc, "detail", type(exc).__name__)}
        with self.lock(job_id):
            job = self._keep(job_id, seen, chat_from, cost_from, calls_from)
            if self._mark(job) != mark:  # the job moved on: this answer is for another failure
                self.store.save(job)
                return
            if fix is not None:
                try:
                    self._add_agent_fix(job, fix)
                except BadFix as exc:
                    outcome |= {"reason": exc.reason, "detail": exc.detail}
            self._agent_state(job, **outcome)
            self.store.save(job)

    def chat(self, job_id: str, text: str) -> str:
        """The person asks the agent; a change they ask for comes back as a proposal.

        The agent appends the person's turn and its answer to its copy of the
        job; both are kept, with the cost, only once it answered.
        `Agent.answer` gives `(text, fix or None)`; an agent that gives only
        the text proposes nothing.
        """
        if self.agent is None:
            raise PipelineError("no_ai_key", "This worker has no AI key, so the AI cannot answer.")
        if not text.strip():
            raise PipelineError("empty_message", "Write a question first.", 422)
        seen = self.store.get(job_id)
        chat_from, cost_from, calls_from = len(seen.chat), seen.ai_cost_eur, len(calls(seen))
        try:
            out = self.agent.answer(seen, text, JobTools(self, job_id))
        except Exception as exc:
            if not hasattr(exc, "reason"):
                raise
            with self.lock(job_id):
                job = self._keep(job_id, seen, len(seen.chat), cost_from, calls_from)
                self.store.save(job)
            raise PipelineError(exc.reason, getattr(exc, "detail", str(exc))) from None
        answer, fix = out if isinstance(out, tuple) else (out, None)
        with self.lock(job_id):
            job = self._keep(job_id, seen, chat_from, cost_from, calls_from)
            if fix is not None:
                if job.state != "needs_fix" or job.hop != seen.hop:
                    self.store.save(job)
                    raise PipelineError(
                        "wrong_state", f"the job is {job.state}; a fix waits for a failed hop"
                    )
                try:
                    self._add_agent_fix(job, fix)
                except BadFix as exc:
                    self.store.save(job)
                    raise PipelineError(exc.reason, exc.detail, 422) from None
            self.store.save(job)
        return answer
