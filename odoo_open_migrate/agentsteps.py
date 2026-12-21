"""The pipeline's steps that involve the agent: its proposal and the chat.

The agent works on a copy of the job read before it started (its calls take
seconds); what it adds there (its cost, its chat turns, a fix) is copied onto
the saved job under the job's lock. `Pipeline` mixes this in.
"""

from typing import TYPE_CHECKING

from .job import Job, PipelineError
from .recipe import BadFix, Fix, Recipe

if TYPE_CHECKING:
    from .pipeline import Pipeline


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

    def _keep(self, job_id: str, seen: Job, chat_from: int, cost_from: float) -> Job:
        """Copy what the agent did on its own copy of the job onto the saved one.

        The agent works on a job read before it started (its calls take
        seconds); what it adds is its cost and its chat turns. Call under
        the job's lock.
        """
        job = self.store.get(job_id)
        job.ai_cost_eur = round(job.ai_cost_eur + seen.ai_cost_eur - cost_from, 6)
        job.chat = [*job.chat, *seen.chat[chat_from:]]
        return job

    def _add_agent_fix(self, job: Job, fix: Fix) -> Fix:
        """The agent's fix into the recipe, for the hop the job is at. Under the lock."""
        fix.hop = job.hop
        fix.by = "agent"
        recipe = self.store.recipe(job.id)
        recipe.propose(fix)
        self.store.save_recipe(job.id, recipe)
        return fix

    def _propose(self, job_id: str) -> None:
        outcome: dict = {"busy": False}
        seen = self.store.get(job_id)
        chat_from, cost_from = len(seen.chat), seen.ai_cost_eur
        fix = None
        try:
            fix = self.agent.propose(seen, JobTools(self, job_id))
        except BadFix as exc:
            outcome |= {"reason": exc.reason, "detail": exc.detail}
        except Exception as exc:  # the agent failing leaves the job paused, not broken
            reason = getattr(exc, "reason", "agent_error")
            outcome |= {"reason": reason, "detail": getattr(exc, "detail", type(exc).__name__)}
        with self.lock(job_id):
            job = self._keep(job_id, seen, chat_from, cost_from)
            if fix is not None:
                try:
                    self._add_agent_fix(job, fix)
                except BadFix as exc:
                    outcome |= {"reason": exc.reason, "detail": exc.detail}
            job.report["agent"] = outcome
            self.store.save(job)

    def chat(self, job_id: str, text: str) -> str:
        """The person asks the agent; a change they ask for comes back as a proposal.

        The agent appends the person's turn and its answer to its copy of the
        job; both are kept, with the cost, only once it answered.
        """
        if self.agent is None:
            raise PipelineError("no_ai_key", "This worker has no AI key, so the AI cannot answer.")
        if not text.strip():
            raise PipelineError("empty_message", "Write a question first.", 422)
        seen = self.store.get(job_id)
        chat_from, cost_from = len(seen.chat), seen.ai_cost_eur
        try:
            answer = self.agent.answer(seen, text, JobTools(self, job_id))
        except Exception as exc:
            if not hasattr(exc, "reason"):
                raise
            with self.lock(job_id):
                job = self._keep(job_id, seen, len(seen.chat), cost_from)
                self.store.save(job)
            raise PipelineError(exc.reason, getattr(exc, "detail", str(exc))) from None
        fix, self.agent.last_fix = self.agent.last_fix, None
        with self.lock(job_id):
            job = self._keep(job_id, seen, chat_from, cost_from)
            if fix is not None:
                if job.state != "needs_fix":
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
