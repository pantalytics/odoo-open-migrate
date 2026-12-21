from itertools import pairwise
from types import SimpleNamespace as NS

import pytest

from odoo_open_migrate.agent import (
    MAX_TOOL_CALLS,
    MODEL_HARD,
    MODEL_LOOP,
    Agent,
    AgentError,
    asks_for_change,
    check_sql,
    cost_eur,
)
from odoo_open_migrate.job import Error, Job
from odoo_open_migrate.recipe import Fix, Recipe

HOP = "17.0 to 18.0"


def text(t):
    return NS(type="text", text=t)


def use(name, i, **args):
    return NS(type="tool_use", id=f"tu_{i}", name=name, input=args)


def reply(*blocks, stop="tool_use", tokens_in=1000, tokens_out=200):
    usage = NS(
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    return NS(content=list(blocks), stop_reason=stop, usage=usage)


class FakeClient:
    """Returns scripted responses; keeps every request it was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = self

    def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


class FakeTools:
    def __init__(self, recipe=None):
        self.calls = []
        self._recipe = recipe or Recipe()

    def read_log(self, hop, lines):
        self.calls.append(("read_log", hop, lines))
        return "\n".join(f"line {i}" for i in range(500)) + "\nERROR: column x_old does not exist"

    def query(self, db, sql):
        self.calls.append(("query", db, sql))
        return [{"id": i, "name": "n" * 500} for i in range(50)]

    def recipe(self):
        return self._recipe


def job(**kw):
    j = Job(id="abc123", filename="b.zip", source="17.0", edition="community", modules=40)
    j.target, j.state, j.hop = "19.0", "needs_fix", HOP
    j.hops = ["17.0 to 18.0", "18.0 to 19.0"]
    j.error = Error("hop_failed", "OpenUpgrade stopped on sale", HOP, "Traceback\nKeyError: x")
    for k, v in kw.items():
        setattr(j, k, v)
    return j


FIX_ARGS = {
    "hop": HOP,
    "when": "pre",
    "kind": "uninstall",
    "body": "sale_old_report",
    "why": "An old sales report app blocks the upgrade; it has no data.",
}


def test_propose_reads_queries_and_proposes():
    client = FakeClient(
        reply(
            use("read_log", 1, hop=HOP, lines=1000),
            use("query", 2, db="work", sql="SELECT id, name FROM sale_order LIMIT 5"),
        ),
        reply(text("Found it."), use("propose_fix", 3, **FIX_ARGS)),
    )
    tools = FakeTools()
    j = job()
    fix = Agent(client).propose(j, tools)
    assert isinstance(fix, Fix)
    assert (fix.hop, fix.kind, fix.body, fix.approved, fix.by) == (
        HOP,
        "uninstall",
        "sale_old_report",
        False,
        "agent",
    )
    assert tools.recipe().fixes == []  # the caller adds it
    assert j.chat[-1] == {"role": "ai", "text": FIX_ARGS["why"] + " Shall I?"}
    assert tools.calls[0] == ("read_log", HOP, 200)  # capped
    first = client.requests[0]
    assert first["model"] == MODEL_LOOP
    assert first["tool_choice"] == {"type": "auto"}
    assert {t["name"] for t in first["tools"]} == {"read_log", "query", "propose_fix"}
    system = first["system"]
    for rule in ("read-only", "LIMIT", "Only the job's recipe", "One fix at a time", HOP):
        assert rule in system
    assert "KeyError: x" in first["messages"][0]["content"]
    results = client.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["tu_1", "tu_2"]
    assert results[0]["content"].count("\n") == 199
    rows = results[1]["content"]
    assert rows.count('"id"') == 20 and "n" * 201 not in rows  # few rows, short cells
    assert j.ai_cost_eur > 0


def test_cost_from_usage():
    usage = NS(
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )
    assert cost_eur(MODEL_LOOP, usage) == pytest.approx((2.0 + 1.0) * 0.95)
    assert cost_eur(MODEL_HARD, usage) == pytest.approx((4.0 + 2.0) * 0.95)


def test_opus_after_two_failed_fixes():
    client = FakeClient(reply(use("propose_fix", 1, **FIX_ARGS)))
    Agent(client).propose(job(tries={HOP: 2}), FakeTools())
    assert client.requests[0]["model"] == MODEL_HARD


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM res_partner",
        "SELECT * FROM res_partner",
        "SELECT * FROM res_partner LIMIT 500",
        "SELECT 1 LIMIT 1; DROP TABLE x",
        "/* SELECT */ DELETE FROM x LIMIT 1",
    ],
)
def test_sql_guard_refuses(sql):
    """The shared rule (runner.readonly.check) plus the LIMIT. A data-modifying CTE,
    SELECT INTO and FOR UPDATE fail in the runner's read-only transaction instead."""
    with pytest.raises(ValueError):
        check_sql(sql)


def test_sql_guard_allows_bounded_select():
    check_sql("SELECT id, comment, create_date FROM res_partner WHERE name = 'delete me' LIMIT 20;")


def test_refused_query_goes_back_as_error_and_never_runs():
    client = FakeClient(
        reply(use("query", 1, db="work", sql="UPDATE res_partner SET active = false")),
        reply(use("query", 2, db="prod", sql="SELECT 1 LIMIT 1")),
        reply(use("read_log", 3, hop="16.0 to 17.0", lines=10)),
        reply(text("I see no safe fix."), stop="end_turn"),
    )
    tools = FakeTools()
    j = job()
    assert Agent(client).propose(j, tools) is None
    assert tools.calls == []
    for n in (1, 2, 3):
        result = client.requests[n]["messages"][-1]["content"][0]
        assert result["is_error"] is True
    assert j.chat == [{"role": "ai", "text": "I see no safe fix."}]


def test_bad_fix_goes_back_and_the_model_tries_again():
    client = FakeClient(
        reply(use("propose_fix", 1, **{**FIX_ARGS, "hop": "18.0 to 19.0"})),
        reply(use("propose_fix", 2, **{**FIX_ARGS, "kind": "rename", "body": "one"})),
        reply(use("propose_fix", 3, **FIX_ARGS)),
    )
    fix = Agent(client).propose(job(), FakeTools())
    assert fix.body == "sale_old_report"
    assert "other_hop" in client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "bad_rename" in client.requests[2]["messages"][-1]["content"][0]["content"]


def test_at_most_eight_tool_calls():
    responses = [reply(use("read_log", i, hop=HOP, lines=5)) for i in range(MAX_TOOL_CALLS + 1)]
    client = FakeClient(*responses)
    with pytest.raises(AgentError) as exc:
        Agent(client).propose(job(), FakeTools())
    assert exc.value.reason == "ai_steps"
    assert len(client.requests) == MAX_TOOL_CALLS + 1


def test_cap_stops_before_the_call():
    client = FakeClient(reply(use("propose_fix", 1, **FIX_ARGS)))
    j = job(ai_cost_eur=24.99)
    with pytest.raises(AgentError) as exc:
        Agent(client, cap_eur=25.0).propose(j, FakeTools())
    assert exc.value.reason == "ai_cap"
    assert client.requests == []
    assert j.ai_cost_eur == 24.99


def test_cap_stops_mid_loop():
    big = reply(use("read_log", 1, hop=HOP, lines=5), tokens_in=1_000_000, tokens_out=0)
    client = FakeClient(big, reply(use("propose_fix", 2, **FIX_ARGS)))
    j = job()
    with pytest.raises(AgentError) as exc:
        Agent(client, cap_eur=1.92).propose(j, FakeTools())
    assert exc.value.reason == "ai_cap"
    assert len(client.requests) == 1
    assert j.ai_cost_eur == pytest.approx(1.9)


@pytest.mark.parametrize(
    ("stop", "reason"), [("refusal", "ai_refused"), ("max_tokens", "ai_cut_off")]
)
def test_stop_reasons_are_named(stop, reason):
    client = FakeClient(reply(text("..."), stop=stop))
    with pytest.raises(AgentError) as exc:
        Agent(client).propose(job(), FakeTools())
    assert exc.value.reason == reason


def test_no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(AgentError) as exc:
        Agent().propose(job(), FakeTools())
    assert exc.value.reason == "no_ai_key"


def test_existing_fixes_are_in_the_prompt():
    recipe = Recipe()
    recipe.propose(Fix(HOP, "post", "sql", "UPDATE x SET y = 1", "Fill y."))
    client = FakeClient(reply(text("Nothing more."), stop="end_turn"))
    Agent(client).propose(job(), FakeTools(recipe))
    assert "UPDATE x SET y = 1" in client.requests[0]["messages"][0]["content"]


def test_answer_explains_without_propose_fix():
    client = FakeClient(
        reply(use("read_log", 1, hop=HOP, lines=20)),
        reply(text("The sale module stopped on an old column."), stop="end_turn"),
    )
    j = job(chat=[{"role": "ai", "text": "Earlier."}])
    agent = Agent(client)
    out, fix = agent.answer(j, "What went wrong?", FakeTools())
    assert fix is None
    assert out == "The sale module stopped on an old column."
    assert {t["name"] for t in client.requests[0]["tools"]} == {"read_log", "query"}
    sent = client.requests[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[-1]["content"] == "What went wrong?"
    assert j.chat[-2:] == [
        {"role": "person", "text": "What went wrong?"},
        {"role": "ai", "text": out},
    ]
    assert not hasattr(agent, "last_fix")
    assert [c["tool"] for c in j.report["agent"]["calls"]] == ["read_log"]


def test_answer_may_propose_when_asked_for_a_change():
    client = FakeClient(reply(use("propose_fix", 1, **FIX_ARGS)))
    agent = Agent(client)
    j = job()
    out, fix = agent.answer(j, "Can you uninstall that report instead?", FakeTools())
    assert "propose_fix" in {t["name"] for t in client.requests[0]["tools"]}
    assert fix.body == "sale_old_report"
    assert out == FIX_ARGS["why"] + " Shall I?"
    assert j.chat[-1] == {"role": "ai", "text": out}


def test_asks_for_change():
    assert asks_for_change("Please try something else")
    assert not asks_for_change("Why did it stop?")


def test_answer_sends_the_person_once_and_never_two_user_turns_in_a_row():
    client = FakeClient(reply(text("Because of an old column."), stop="end_turn"))
    # a chat that starts with the person (no proposal text) and has two of theirs
    chat = [
        {"role": "person", "text": "Hello?"},
        {"role": "person", "text": "Anyone?"},
        {"role": "ai", "text": "Here."},
    ]
    j = job(chat=list(chat))
    Agent(client).answer(j, "Why did it stop?", FakeTools())
    sent = client.requests[0]["messages"]
    roles = [m["role"] for m in sent]
    assert all(a != b for a, b in pairwise(roles)), roles
    assert roles[0] == "user" and roles[-1] == "user"
    assert sum(m["content"].count("Why did it stop?") for m in sent) == 1
    assert "Hello?" in sent[0]["content"] and "Anyone?" in sent[0]["content"]
    assert j.chat[len(chat) :] == [
        {"role": "person", "text": "Why did it stop?"},
        {"role": "ai", "text": "Because of an old column."},
    ]


class Refusal(Exception):
    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


def test_a_tool_that_refuses_goes_back_to_the_model_as_an_error():
    class Refusing(FakeTools):
        def query(self, db, sql):
            raise Refusal("query_failed", "relation x does not exist")

        def read_log(self, hop, lines):
            raise Refusal("no_log", "the log of 17.0 to 18.0 is gone")

    client = FakeClient(
        reply(use("query", 1, db="work", sql="SELECT id FROM x LIMIT 5")),
        reply(use("read_log", 2, hop=HOP, lines=20)),
        reply(text("I cannot read it."), stop="end_turn"),
    )
    assert Agent(client).propose(job(), Refusing()) is None
    first = client.requests[1]["messages"][-1]["content"][0]
    second = client.requests[2]["messages"][-1]["content"][0]
    assert (first["is_error"], first["content"]) == (
        True,
        "query_failed: relation x does not exist",
    )
    assert second["is_error"] is True and second["content"].startswith("no_log: ")


def test_a_tool_bug_is_not_hidden_from_the_caller():
    class Broken(FakeTools):
        def query(self, db, sql):
            raise KeyError("bug")

    client = FakeClient(reply(use("query", 1, db="work", sql="SELECT 1 LIMIT 1")))
    with pytest.raises(KeyError):
        Agent(client).propose(job(), Broken())


def test_the_log_the_model_reads_is_redacted():
    class Quoting(FakeTools):
        def read_log(self, hop, lines):
            return (
                "ERROR odoo.sql_db: duplicate key value violates unique constraint\n"
                "DETAIL: Key (vat)=(NL123456789B01) already exists.\n"
                "ERROR: value 'Jan Jansen, Dorpsstraat 1' is too long for 'res_partner'"
            )

    client = FakeClient(
        reply(use("read_log", 1, hop=HOP, lines=20)),
        reply(text("Done."), stop="end_turn"),
    )
    Agent(client).propose(job(), Quoting())
    content = client.requests[1]["messages"][-1]["content"][0]["content"]
    assert "NL123456789B01" not in content and "Jansen" not in content
    assert "'res_partner'" in content and "(vat)=(?)" in content


def test_the_prompt_says_query_rows_go_to_the_provider():
    client = FakeClient(reply(text("Nothing."), stop="end_turn"))
    Agent(client).propose(job(), FakeTools())
    assert "sent to you, the model provider" in client.requests[0]["system"]


def test_every_tool_call_is_logged_on_the_job_without_rows():
    client = FakeClient(
        reply(use("read_log", 1, hop=HOP, lines=10)),
        reply(use("query", 2, db="work", sql="SELECT id FROM res_partner LIMIT 5")),
        reply(use("query", 3, db="work", sql="DELETE FROM res_partner")),
        reply(use("propose_fix", 4, **FIX_ARGS)),
    )
    j = job()
    Agent(client).propose(j, FakeTools())
    assert j.report["agent"]["calls"] == [
        {"tool": "read_log", "hop": HOP, "is_error": False},
        {"tool": "query", "sql": "SELECT id FROM res_partner LIMIT 5", "is_error": False},
        {"tool": "query", "sql": "DELETE FROM res_partner", "is_error": True},
        {"tool": "propose_fix", "hop": HOP, "is_error": False},
    ]


def test_the_client_waits_120_seconds_and_retries_twice(monkeypatch):
    import odoo_open_migrate.agent as agent_mod

    made = {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(agent_mod.anthropic, "Anthropic", lambda **kw: made.update(kw) or "c")
    assert Agent().client == "c"
    assert made == {"timeout": 120, "max_retries": 2}


def _api_errors():
    import anthropic
    import httpx

    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def status(kind, code):
        return kind("x", response=httpx.Response(code, request=request), body=None)

    return [
        (status(anthropic.AuthenticationError, 401), "ai_key_refused"),
        (status(anthropic.NotFoundError, 404), "ai_model_unknown"),
        (status(anthropic.BadRequestError, 400), "ai_bad_request"),
        (status(anthropic.RateLimitError, 429), "ai_rate_limited"),
        (anthropic.APIConnectionError(request=request), "ai_unreachable"),
        (anthropic.APITimeoutError(request=request), "ai_unreachable"),
        (status(anthropic.InternalServerError, 500), "ai_unreachable"),
    ]


@pytest.mark.parametrize(("error", "reason"), _api_errors())
def test_api_errors_are_fixed_words(error, reason):
    class Raises(FakeClient):
        def create(self, **kwargs):
            raise error

    with pytest.raises(AgentError) as exc:
        Agent(Raises()).propose(job(), FakeTools())
    assert exc.value.reason == reason


def test_another_chats_reservation_counts_against_the_cap():
    client = FakeClient()
    j = job()
    j.report["agent"] = {"reserved_eur": 24.99}
    with pytest.raises(AgentError) as exc:
        Agent(client, cap_eur=25.0).propose(j, FakeTools())
    assert exc.value.reason == "ai_cap" and client.requests == []
