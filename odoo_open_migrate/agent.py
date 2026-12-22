"""The AI that proposes fixes when a hop breaks (docs/plan.md 3.3 and 3.5).

It reads the hop's log, queries the databases read-only and proposes one fix
for the job's recipe, in plain words. It never adds the fix itself: the
caller puts the returned `Fix` in the recipe with `Recipe.propose`, and only a
person's yes approves it. A fix runs on the next run, on a copy.

The model is Claude, through the Anthropic API: Sonnet for the loop, Opus
once two fixes failed on the same hop. Every call is priced from its usage
and added to `job.ai_cost_eur`; a call that could take the job past the cap
is not made.

Refusals are `AgentError` with a fixed reason: `no_ai_key`, `ai_cap`,
`ai_steps` (the tool calls are spent), `ai_refused` (the model declined),
`ai_cut_off` (the answer hit its length limit), and what the API answered:
`ai_key_refused` (the key is not accepted), `ai_model_unknown`,
`ai_bad_request`, `ai_rate_limited` (rate limited), `ai_unreachable` (no answer in
time, or another API error).

Every tool call is logged on the job it works on, in `report.agent.calls`.
"""

import json
import os
import re
from typing import Any, Protocol

import anthropic

from .job import Job
from .recipe import KINDS, WHEN, BadFix, Fix, Recipe
from .runner import RunError, readonly
from .runner.logtail import redact

MODEL_LOOP = "claude-sonnet-5-5"
MODEL_HARD = "claude-opus-5-5"
HARD_AFTER_FAILED_FIXES = 2

# Anthropic's list prices in USD per million tokens (input, output, cache
# read), as published on https://platform.claude.com/docs/en/about-claude/pricing
# and read on 2026-12-21. A cache write costs 1.25 times the input price.
PRICES_USD = {
    MODEL_LOOP: (2.00, 10.00, 0.10),
    MODEL_HARD: (4.00, 20.00, 0.20),
}
CACHE_WRITE_FACTOR = 1.25
# A fixed rate, set on the high side so the cap holds when the dollar
# rises; not fetched at run time.
EUR_PER_USD = 0.95

MAX_TOKENS = 4096
MAX_TOOL_CALLS = 8
MAX_LOG_LINES = 200
MAX_ROWS = 20
MAX_CELL = 200
PROMPT_LOG_LINES = 60
CHARS_PER_TOKEN = 3  # for the estimate before a call; real text runs nearer 4
TIMEOUT = 120  # seconds per API call
RETRIES = 2

SYSTEM = """\
You help upgrade an Odoo database one major version at a time with OpenUpgrade.
A hop failed. Find out why and propose one fix for the job's recipe.

Rules you never break:
- SQL is read-only: one SELECT (or WITH ... SELECT) per query, always with a LIMIT of
  at most 20. Never read a whole table.
- Only the job's recipe can change. You never change OpenUpgrade, Odoo, the
  source backup or the app code. A fix is a pre or post step on this hop:
  sql (run on the copy), uninstall (a module name), rename ("old new") or skip (the
  name of one of our own steps, "own step <name>" in the log, to leave it out).
- An own step that stops the hop protects the person's data. Propose a skip only when
  you also say in `why` what goes wrong without it.
- Nothing outside this hop ({hop}).
- One fix at a time. Propose it with propose_fix and stop.
- Say why in one or two plain sentences a business owner understands. No jargon,
  no em dashes.
- The database `ref` is the backup as restored; `work` is the copy being upgraded.
- What your queries return (at most 20 rows, each value cut at 200 characters) is
  sent to you, the model provider, as part of this conversation. Ask only for the
  few rows and columns the error is about.
"""

ANSWER_RULES = """\
Now a person asks you something in the chat. Answer in a few plain sentences.
Use the tools when you need facts. {fix_rule}
"""

_CHANGE_WORDS = re.compile(
    r"\b(fix|change|try|apply|drop|remove|uninstall|rename|skip|instead|propose|do it)\b",
    re.IGNORECASE,
)
_LIMIT = re.compile(r"\blimit\s+(\d+)\s*$", re.IGNORECASE)


class AgentError(Exception):
    """The agent stopped. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class AgentTools(Protocol):
    def read_log(self, hop: str, lines: int) -> str:
        """The last `lines` lines of the hop's log."""

    def query(self, db: str, sql: str) -> list[dict]:
        """Read-only SQL on `ref` or `work`."""

    def recipe(self) -> Recipe:
        """The job's recipe as it stands."""


def _tool(name: str, description: str, properties: dict) -> dict:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


READ_LOG = _tool(
    "read_log",
    f"Read the last lines of this hop's upgrade log (at most {MAX_LOG_LINES}).",
    {"hop": {"type": "string"}, "lines": {"type": "integer"}},
)
QUERY = _tool(
    "query",
    "Run one read-only SELECT with LIMIT 20 or less on `ref` (the backup as restored) "
    "or `work` (the copy being upgraded). Returns at most 20 rows.",
    {"db": {"type": "string", "enum": ["ref", "work"]}, "sql": {"type": "string"}},
)
PROPOSE_FIX = _tool(
    "propose_fix",
    "Propose one fix for this hop's recipe. A person must say yes before it runs.",
    {
        "hop": {"type": "string"},
        "when": {"type": "string", "enum": list(WHEN)},
        "kind": {"type": "string", "enum": list(KINDS)},
        "body": {"type": "string"},
        "why": {"type": "string"},
    },
)


def cost_eur(model: str, usage: Any) -> float:
    """What one call cost, from its usage, in euros."""
    price_in, price_out, price_read = PRICES_USD[model]
    tokens_in = getattr(usage, "input_tokens", 0) or 0
    tokens_out = getattr(usage, "output_tokens", 0) or 0
    read = getattr(usage, "cache_read_input_tokens", 0) or 0
    write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    usd = (
        tokens_in * price_in
        + tokens_out * price_out
        + read * price_read
        + write * price_in * CACHE_WRITE_FACTOR
    ) / 1_000_000
    return usd * EUR_PER_USD


def most_eur(model: str, request_chars: int) -> float:
    """An upper bound for the next call: every character a token, at most MAX_TOKENS out."""
    price_in, price_out, _ = PRICES_USD[model]
    tokens_in = request_chars // CHARS_PER_TOKEN + 1
    return (tokens_in * price_in + MAX_TOKENS * price_out) / 1_000_000 * EUR_PER_USD


def check_sql(sql: str) -> None:
    """The query rule both doors share (`runner.readonly.check`: one SELECT or WITH
    statement) plus the agent's own: a LIMIT of 20 or less. Raises ValueError.

    What starts with SELECT or WITH and still writes (a data-modifying CTE,
    SELECT INTO, FOR UPDATE) fails in the runner's read-only transaction.
    """
    try:
        text = readonly.check(sql)
    except RunError as exc:
        raise ValueError(exc.detail) from None
    limit = _LIMIT.search(text)
    if not limit or int(limit.group(1)) > MAX_ROWS:
        raise ValueError(f"end the query with LIMIT {MAX_ROWS} or less")


def _cell(value: Any) -> Any:
    plain = isinstance(value, str | int | float | bool) or value is None
    text = value if plain else str(value)
    if isinstance(text, str) and len(text) > MAX_CELL:
        return text[:MAX_CELL] + "..."
    return text


def capped(rows: list[dict]) -> list[dict]:
    """At most MAX_ROWS rows, each value cut at MAX_CELL characters: what leaves the job."""
    return [{k: _cell(v) for k, v in r.items()} for r in rows[:MAX_ROWS]]


def _rows(rows: list[dict]) -> str:
    return json.dumps(capped(rows), default=str)


def log_call(job: Job, tool: str, args: dict, is_error: bool) -> None:
    """One tool call on `job.report.agent.calls`: the tool, its SQL or hop, never the rows."""
    entry: dict = {"tool": tool}
    if tool == "query":
        entry["sql"] = str(args.get("sql", ""))[:2000]
    else:
        entry["hop"] = str(args.get("hop", ""))
    entry["is_error"] = is_error
    agent = job.report.get("agent")
    if not isinstance(agent, dict):
        agent = job.report["agent"] = {"busy": False}
    agent.setdefault("calls", []).append(entry)


# The API's refusals, as fixed words. APITimeoutError is an APIConnectionError.
API_ERRORS = (
    (anthropic.AuthenticationError, "ai_key_refused", "the AI key was not accepted"),
    (anthropic.NotFoundError, "ai_model_unknown", "the AI model is not known to the API"),
    (anthropic.BadRequestError, "ai_bad_request", "the AI API refused the request"),
    (anthropic.RateLimitError, "ai_rate_limited", "the AI is busy; ask again in a minute"),
    (anthropic.APIConnectionError, "ai_unreachable", "the AI did not answer in time"),
)


def api_error(exc: Exception) -> "AgentError":
    for kind, reason, detail in API_ERRORS:
        if isinstance(exc, kind):
            return AgentError(reason, detail)
    return AgentError("ai_unreachable", f"the AI did not answer ({type(exc).__name__})")


def _tail(text: str, lines: int) -> str:
    return "\n".join(text.splitlines()[-lines:])


def redacted(text: str) -> str:
    """Log text with quoted values taken out, line by line (runner/logtail.py)."""
    return "\n".join(redact(line) for line in text.splitlines())


def _merged(messages: list[dict]) -> list[dict]:
    """Join turns of the same role: the API wants user and assistant to alternate."""
    out: list[dict] = []
    for message in messages:
        if out and out[-1]["role"] == message["role"]:
            out[-1] = {**out[-1], "content": out[-1]["content"] + "\n\n" + message["content"]}
        else:
            out.append(dict(message))
    return out


def asks_for_change(text: str) -> bool:
    """Whether the person asks for a change, so the agent may propose a fix."""
    return bool(_CHANGE_WORDS.search(text))


class Agent:
    def __init__(self, client: Any = None, cap_eur: float = 25.0):
        self._client = client
        self.cap_eur = cap_eur

    @property
    def client(self) -> Any:
        if self._client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise AgentError("no_ai_key", "ANTHROPIC_API_KEY is not set on this worker")
            self._client = anthropic.Anthropic(timeout=TIMEOUT, max_retries=RETRIES)
        return self._client

    def model_for(self, job: Job) -> str:
        if job.tries.get(job.hop, 0) >= HARD_AFTER_FAILED_FIXES:
            return MODEL_HARD
        return MODEL_LOOP

    # The context every conversation starts from -----------------------------

    def _context(self, job: Job, tools: AgentTools) -> str:
        error = job.error
        fixes = [f for f in tools.recipe().fixes if f.hop == job.hop]
        lines = [
            f"Hop: {job.hop} (from {job.source} to {job.target}, {job.edition}).",
            f"Fixes tried on this hop so far: {job.tries.get(job.hop, 0)}.",
        ]
        if error:
            lines.append(f"Error: {error.reason}: {error.detail}")
            if error.log_tail:
                lines.append("Log tail:\n" + _tail(error.log_tail, PROMPT_LOG_LINES))
        if fixes:
            lines.append("The recipe for this hop already has:")
            lines += [
                f"- [{'approved' if f.approved else 'proposed'}] {f.when} {f.kind}: "
                f"{f.body} ({f.why})"
                for f in fixes
            ]
        return "\n".join(lines)

    # The loop ---------------------------------------------------------------

    def _call(self, job: Job, model: str, system: str, tools: list, messages: list) -> Any:
        size = len(system) + len(json.dumps(tools)) + len(json.dumps(messages, default=str))
        held = (job.report.get("agent") or {}).get("reserved_eur") or 0.0  # another chat's
        if job.ai_cost_eur + held + most_eur(model, size) > self.cap_eur:
            raise AgentError(
                "ai_cap",
                f"the AI has used EUR {job.ai_cost_eur:.2f} of the EUR {self.cap_eur:.2f}"
                " for this job; a person takes over",
            )
        try:
            response = self.client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=tools,
                tool_choice={"type": "auto"},
                messages=messages,
            )
        except anthropic.APIError as exc:
            raise api_error(exc) from None
        job.ai_cost_eur = round(job.ai_cost_eur + cost_eur(model, response.usage), 6)
        if response.stop_reason == "refusal":
            raise AgentError("ai_refused", "the AI declined to work on this; a person takes over")
        if response.stop_reason == "max_tokens":
            raise AgentError("ai_cut_off", "the AI's answer was cut off at its length limit")
        return response

    def _run_tool(self, job: Job, tools: AgentTools, name: str, args: dict) -> tuple[str, bool]:
        """(result text, is_error) for one tool call that is not propose_fix.

        A refusal from the tool itself (a `reason` and a `detail`, such as
        RunError or PipelineError) goes back to the model as an error result,
        so it can try again; anything else is a bug and is raised.
        """
        try:
            return self._tool_result(job, tools, name, args)
        except Exception as exc:
            if not hasattr(exc, "reason"):
                raise
            return f"{exc.reason}: {getattr(exc, 'detail', str(exc))}", True

    def _tool_result(self, job: Job, tools: AgentTools, name: str, args: dict) -> tuple[str, bool]:
        if name == "read_log":
            if args.get("hop") != job.hop:
                return f"only this hop's log: {job.hop}", True
            lines = max(1, min(int(args.get("lines", 50)), MAX_LOG_LINES))
            return redacted(_tail(tools.read_log(job.hop, lines), lines)), False
        if name == "query":
            if args.get("db") not in ("ref", "work"):
                return "db is ref or work", True
            sql = str(args.get("sql", ""))
            try:
                check_sql(sql)
            except ValueError as exc:
                return f"refused: {exc}", True
            return _rows(tools.query(args["db"], sql)), False
        return f"no tool {name}", True

    def _fix(self, job: Job, args: dict) -> Fix:
        if args.get("hop") != job.hop:
            raise BadFix("other_hop", f"a fix here can only be for {job.hop}")
        fix = Fix(
            hop=job.hop,
            when=str(args.get("when", "")),
            kind=str(args.get("kind", "")),
            body=str(args.get("body", "")),
            why=str(args.get("why", "")).strip(),
            by="agent",
        )
        fix.validate()
        return fix

    def _loop(
        self, job: Job, tools: AgentTools, system: str, defs: list, messages: list
    ) -> tuple[str, Fix | None]:
        model = self.model_for(job)
        calls = 0
        while True:
            response = self._call(job, model, system, defs, messages)
            messages.append({"role": "assistant", "content": response.content})
            text = " ".join(b.text for b in response.content if b.type == "text").strip()
            uses = [b for b in response.content if b.type == "tool_use"]
            if not uses:
                return text, None
            results = []
            for use in uses:
                calls += 1
                if calls > MAX_TOOL_CALLS:
                    raise AgentError(
                        "ai_steps", f"no fix after {MAX_TOOL_CALLS} steps; a person takes over"
                    )
                args = use.input if isinstance(use.input, dict) else {}
                if use.name == "propose_fix" and any(d["name"] == "propose_fix" for d in defs):
                    try:
                        fix = self._fix(job, args)
                    except BadFix as exc:
                        result, is_error = f"{exc.reason}: {exc.detail}", True
                    else:
                        log_call(job, use.name, args, False)
                        return text, fix
                else:
                    result, is_error = self._run_tool(job, tools, use.name, args)
                log_call(job, use.name, args, is_error)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": use.id,
                        "content": result,
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})

    # What the factory calls -------------------------------------------------

    def propose(self, job: Job, tools: AgentTools) -> Fix | None:
        """Look into the failed hop and propose one fix (not approved), or None.

        The fix is not in the recipe yet: the caller adds it with
        `Recipe.propose` and saves the recipe.
        """
        system = SYSTEM.format(hop=job.hop)
        messages = [{"role": "user", "content": self._context(job, tools)}]
        text, fix = self._loop(job, tools, system, [READ_LOG, QUERY, PROPOSE_FIX], messages)
        if fix is None:
            if text:
                job.chat.append({"role": "ai", "text": text})
            return None
        job.chat.append({"role": "ai", "text": fix.why + " Shall I?"})
        return fix

    def answer(
        self, job: Job, text: str, tools: AgentTools, *, allow_fix: bool | None = None
    ) -> tuple[str, Fix | None]:
        """Answer the person in the chat: (the answer, a proposed fix or None).

        Appends both turns to `job.chat`. `text` is the person's new message;
        it must not be in `job.chat` yet (this appends it), so the model reads
        it once.

        The agent may propose a fix only when the person asks for a change
        (`asks_for_change`, or `allow_fix` set by the caller); the caller adds
        it to the recipe. Nothing is kept on the agent between calls.
        """
        may_fix = asks_for_change(text) if allow_fix is None else allow_fix
        fix_rule = (
            "If they ask for a change, propose it with propose_fix."
            if may_fix
            else "Do not propose a fix now; explain only."
        )
        system = SYSTEM.format(hop=job.hop) + "\n" + ANSWER_RULES.format(fix_rule=fix_rule)
        messages: list[dict] = [{"role": "user", "content": self._context(job, tools)}]
        for turn in job.chat:
            role = "assistant" if turn["role"] == "ai" else "user"
            messages.append({"role": role, "content": turn["text"]})
        messages.append({"role": "user", "content": text})
        job.chat.append({"role": "person", "text": text})
        defs = [READ_LOG, QUERY, PROPOSE_FIX] if may_fix else [READ_LOG, QUERY]
        reply, fix = self._loop(job, tools, system, defs, _merged(messages))
        if fix is not None:
            reply = fix.why + " Shall I?"
        job.chat.append({"role": "ai", "text": reply})
        return reply, fix
