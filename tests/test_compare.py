import json

from odoo_open_migrate.compare import MOVES, TECHNICAL, Compare, quality
from odoo_open_migrate.recipe import Fix, Recipe


class FakeRunner:
    """Answers `query` from a table of (db, words in the SQL) to rows."""

    def __init__(self, answers):
        self.answers = answers
        self.seen = []

    def query(self, job_dir, db, sql, limit=50):
        self.seen.append((db, sql))
        for (side, words), rows in self.answers.items():
            if side in (db, "*") and all(w in sql for w in words):
                return rows(sql) if callable(rows) else rows
        return []


def counts(table):
    """Rows for check 1's UNION ALL of counts, from {model: n}."""

    def answer(sql):
        return [{"model": m, "n": n} for m, n in table.items() if f"'{m}' AS model" in sql]

    return answer


def runner_for(ref, work, extra=None):
    answers = {
        ("ref", ("FROM ir_model WHERE",)): [{"model": m} for m in ref],
        ("work", ("FROM ir_model WHERE",)): [{"model": m} for m in work],
        ("ref", ("pg_class",)): [{"t": m.replace(".", "_")} for m in ref],
        ("work", ("pg_class",)): [{"t": m.replace(".", "_")} for m in work],
        ("ref", ("count(*) AS n",)): counts(ref),
        ("work", ("count(*) AS n",)): counts(work),
    }
    answers.update(extra or {})
    return FakeRunner(answers)


def test_check1_equal_counts_pass(tmp_path):
    r = runner_for({"res.partner": 3, "sale.order": 2}, {"res.partner": 3, "sale.order": 2})
    result = Compare(r, tmp_path).records()
    assert result["ok"] and result["detail"].startswith("2 models counted")


def test_check1_counts_the_customers_records_only(tmp_path):
    r = runner_for({"res.partner": 3}, {"res.partner": 3})
    Compare(r, tmp_path).records()
    (sql,) = [s for db, s in r.seen if db == "ref" and "count(*)" in s]
    assert "NOT EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module mm" in sql


def test_check1_difference_fails(tmp_path):
    r = runner_for({"res.partner": 3}, {"res.partner": 2})
    result = Compare(r, tmp_path).records()
    assert not result["ok"] and "res.partner 3 to 2" in result["detail"]


def test_check1_model_on_one_side_is_listed_not_failed(tmp_path):
    r = runner_for(
        {"res.partner": 3, "res.partner.title": 0, "old.model": 4},
        {"res.partner": 3, "new.model": 1},
    )
    result = Compare(r, tmp_path).records()
    assert result["ok"]
    assert "only in the source, with records: old.model (4)" in result["detail"]
    assert (
        "only in the source, empty: 1" in result["detail"]
        and "new in the target: 1" in result["detail"]
    )


def test_check1_merge_explains_a_difference(tmp_path):
    assert MOVES["sale.order.template.option"] == "sale.order.template.line"
    ref = {"sale.order.template.line": 4, "sale.order.template.option": 3}
    r = runner_for(ref, {"sale.order.template.line": 8})
    result = Compare(r, tmp_path).records()
    assert (
        result["ok"]
        and "sale.order.template.line 4 to 8 (from sale.order.template.option)" in result["detail"]
    )
    # A merge that lost records is not explained.
    r = runner_for(ref, {"sale.order.template.line": 6})
    assert not Compare(r, tmp_path).records()["ok"]


def test_check1_skips_technical_models(tmp_path):
    assert "ir.model.data" in TECHNICAL
    r = runner_for({"ir.model.data": 10, "res.partner": 1}, {"ir.model.data": 99, "res.partner": 1})
    assert Compare(r, tmp_path).records()["ok"]


def test_check2_trial_balance(tmp_path):
    row = {"company_id": 1, "account_id": 7, "month": "2026-01", "debit": "10.00", "credit": "0.00"}
    models = {"account.move.line": 1, "account.account": 1}
    same = runner_for(models, models, {("*", ("parent_state = 'posted' GROUP BY",)): [row]})
    assert Compare(same, tmp_path).trial_balance()["ok"]
    changed = runner_for(
        models,
        models,
        {
            ("ref", ("parent_state = 'posted' GROUP BY",)): [row],
            ("work", ("parent_state = 'posted' GROUP BY",)): [{**row, "debit": "10.01"}],
        },
    )
    result = Compare(changed, tmp_path).trial_balance()
    assert not result["ok"] and "1/7/2026-01" in result["detail"]


def test_check2_without_accounting(tmp_path):
    r = runner_for({"res.partner": 1}, {"res.partner": 1})
    result = Compare(r, tmp_path).trial_balance()
    assert result["ok"] and "nothing to compare" in result["detail"]


def test_check4_value_not_compared_when_layer_gone(tmp_path):
    ref = {"stock.quant": 1, "stock.valuation.layer": 1}
    r = runner_for(ref, {"stock.quant": 1})
    result = Compare(r, tmp_path).stock()
    assert result["ok"] and "value not compared" in result["detail"]


def test_check5_missing_attachment(tmp_path):
    extra = {
        ("ref", ("md5(string_agg",)): [{"b": 0, "n": 2, "h": "x"}],
        ("work", ("md5(string_agg",)): [{"b": 0, "n": 1, "h": "y"}],
        ("ref", ("AS c FROM ir_attachment",)): [{"id": 1, "c": "a"}, {"id": 2, "c": "b"}],
        ("work", ("AS c FROM ir_attachment",)): [{"id": 1, "c": "a"}],
        ("*", ("pg_class",)): [{"t": "ir_attachment"}],
    }
    result = Compare(FakeRunner(extra), tmp_path).attachments()
    assert not result["ok"] and "1 missing: ids 2" in result["detail"]


def test_check6_template_user_may_go(tmp_path):
    users = [
        {"id": 2, "login": "admin", "active": True, "owned": True},
        {"id": 3, "login": "default", "active": False, "owned": True},
    ]
    extra = {
        ("ref", ("FROM res_users",)): users,
        ("work", ("FROM res_users",)): users[:1],
    }
    result = Compare(FakeRunner(extra), tmp_path).users()
    assert result["ok"] and "template users dropped by the hop: ids 3" in result["detail"]
    extra[("work", ("FROM res_users",))] = users[1:]
    result = Compare(FakeRunner(extra), tmp_path).users()
    assert not result["ok"] and "users gone: ids 2" in result["detail"]


def test_check6_lost_group(tmp_path):
    users = [{"id": 2, "login": "admin", "active": True, "owned": True}]
    extra = {
        ("*", ("FROM res_users",)): users,
        ("ref", ("WITH RECURSIVE",)): [
            {"uid": 2, "g": "base.group_system"},
            {"uid": 2, "g": "base.gone"},
        ],
        ("work", ("WITH RECURSIVE",)): [],
        ("work", ("model = 'res.groups'",)): [{"g": "base.group_system"}],
    }
    result = Compare(FakeRunner(extra), tmp_path).users()
    assert not result["ok"] and "1 group memberships lost" in result["detail"]
    assert "1 groups not in the target version: base.gone" in result["detail"]


def test_check7_reads_the_logs(tmp_path):
    good = tmp_path / "18.0-19.0.log"
    good.write_text("2026-12-21 10:00:00,000 1 INFO work odoo: ok\n2026-12-21 1 WARNING work x\n")
    result = Compare.log([good])
    assert result["ok"] and result["detail"] == "0 error lines, 1 warnings in 1 hop logs"
    bad = tmp_path / "17.0-18.0.log"
    bad.write_text("2026-12-21 10:00:00,000 1 ERROR work odoo.sql_db: bad query: 'Acme BV'\n")
    result = Compare.log([bad, good])
    assert not result["ok"] and "17.0-18.0" in result["detail"] and "Acme" not in result["detail"]
    assert not Compare.log([tmp_path / "missing.log"])["ok"]
    assert not Compare.log([])["ok"]


def test_check8_modules(tmp_path):
    recipe = Recipe()
    for kind, body in (("uninstall", "dropped"), ("rename", "old_name new_name")):
        recipe.propose(Fix(hop="18.0 to 19.0", when="pre", kind=kind, body=body, why="test"))
    for f in recipe.fixes:
        recipe.approve(f.id)
    recipe.save(tmp_path / "recipe.json")
    extra = {
        ("ref", ("state = 'installed'",)): [
            {"name": n} for n in ("base", "sale", "dropped", "old_name", "merged")
        ],
        ("work", ("SELECT name, state",)): [
            {"name": "base", "state": "installed"},
            {"name": "sale", "state": "installed"},
            {"name": "dropped", "state": "uninstalled"},
            {"name": "new_name", "state": "installed"},
        ],
    }
    result = Compare(FakeRunner(extra), tmp_path).modules()
    assert result["ok"], result
    assert "renamed or merged by the hop: merged" in result["detail"]
    extra[("work", ("SELECT name, state",))][1]["state"] = "to upgrade"
    result = Compare(FakeRunner(extra), tmp_path).modules()
    assert not result["ok"] and "pending: sale (to upgrade)" in result["detail"]


def test_quality_returns_ten_checks(tmp_path):
    log = tmp_path / "18.0-19.0.log"
    log.write_text("")
    checks = quality(FakeRunner({}), tmp_path, [log])
    assert [c["n"] for c in checks] == list(range(1, 11))
    assert set(checks[0]) == {"n", "name", "ok", "detail"}
    assert checks[8]["ok"] is None and checks[8]["detail"] == "not run in v1"
    assert checks[9]["ok"] is None
    json.dumps(checks)
