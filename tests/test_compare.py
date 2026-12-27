import json

import pytest

from odoo_open_migrate import compare, compare_files
from odoo_open_migrate.compare import MOVES, TECHNICAL, Compare, quality
from odoo_open_migrate.recipe import Fix, Recipe
from odoo_open_migrate.runner import RunError


class FakeRunner:
    """Answers `query` from a table of (db, words in the SQL) to rows."""

    def __init__(self, answers):
        self.answers = answers
        self.seen = []
        self.timeouts = []

    def query(self, job_dir, db, sql, limit=50, timeout_ms=60_000):
        self.seen.append((db, sql))
        self.timeouts.append(timeout_ms)
        for (side, words), rows in self.answers.items():
            if side in (db, "*") and all(w in sql for w in words):
                return rows(sql) if callable(rows) else rows
        return []

    def screens(self, job_dir, target, addons, gone):
        return {"views": [], "actions": [], "refs": [], "pages": [], "looked": {}}


SECRETS = {"password": "h1", "second_step": "h2"}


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


def test_check3_an_item_open_again_does_not_hide_behind_one_too_far_paid(tmp_path):
    models = {"account.move.line": 1, "account.account": 1}
    r = runner_for(models, models)
    Compare(r, tmp_path).open_items()
    (sql,) = {s for _, s in r.seen if "amount_residual" in s}
    assert "HAVING round(sum(abs(l.amount_residual)), 2) <> 0" in sql


def stock_runner(moved, left=((), ()), revalued=(), prices=("5", "5"), keep_table=True):
    """Product 7 of company 1: what the moves are worth before and after, and so on."""
    ref = {"stock.quant": 1, "stock.valuation.layer": 1}

    def rows(value):
        return [{"company_id": 1, "product_id": 7, "value": value}] if value else []

    tables = [{"t": "stock_quant"}] + [{"t": "stock_valuation_layer"}] * keep_table
    return runner_for(
        ref,
        {"stock.quant": 1},
        {
            ("work", ("pg_class",)): tables,
            ("ref", ("SELECT company_id, product_id, value FROM stock_val",)): rows(moved[0]),
            ("work", ("CASE WHEN is_in",)): rows(moved[1]),
            ("ref", ("round(sum(remaining_value), 2)",)): rows(left[0]),
            ("work", ("m.value * l.left_qty",)): rows(left[1]),
            ("ref", ("left_value - value",)): [{"company_id": 1, "product_id": 7}] * bool(revalued),
            ("ref", ("jsonb_each_text",)): [{"company_id": "1", "product_id": 7, "price": "5"}],
            ("work", ("jsonb_each_text",)): [
                {"company_id": "1", "product_id": 7, "price": prices[1]}
            ],
        },
    )


def test_check4_compares_the_value_on_the_moves(tmp_path):
    same = Compare(stock_runner((130.0, 130.0)), tmp_path).stock()
    assert same["ok"] and "1 product values compared" in same["detail"]
    other = Compare(stock_runner((130.0, 190.0)), tmp_path).stock()
    assert not other["ok"] and "1 differ (company_id/product_id): 1/7" in other["detail"]
    price = Compare(stock_runner((130.0, 130.0), prices=("5", "6")), tmp_path).stock()
    assert not price["ok"] and "1 cost prices differ" in price["detail"]


def test_check4_a_revalued_receipt_is_compared_on_what_is_left(tmp_path):
    good = stock_runner((130.0, 162.0), left=(66.0, 66.0), revalued=True)
    assert Compare(good, tmp_path).stock()["ok"]
    lost = stock_runner((130.0, 162.0), left=(66.0, 40.0), revalued=True)
    assert not Compare(lost, tmp_path).stock()["ok"]


def test_check4_says_so_when_the_old_values_are_gone(tmp_path):
    result = Compare(stock_runner((130.0, 130.0), keep_table=False), tmp_path).stock()
    assert not result["ok"] and "cannot be compared" in result["detail"]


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
        {"id": 2, "login": "admin", "active": True, "owned": True, **SECRETS},
        {"id": 3, "login": "default", "active": False, "owned": True, **SECRETS},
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
    users = [{"id": 2, "login": "admin", "active": True, "owned": True, **SECRETS}]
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


def test_check6_work_orders_on_for_everybody_only_with_shop_floor(tmp_path):
    users = [{"id": 2, "login": "ann", "active": True, "owned": False, **SECRETS}]
    both = ["base.group_user", "mrp.group_mrp_routings"]

    def result(apps, *now):
        extra = {
            ("*", ("FROM res_users",)): users,
            ("ref", ("WITH RECURSIVE",)): [{"uid": 2, "g": both[0]}],
            ("work", ("WITH RECURSIVE",)): [{"uid": 2, "g": g} for g in now],
            ("*", ("model = 'res.groups'",)): [{"g": g} for g in (*both, "mrp.group_mrp_user")],
            ("work", ("SELECT name FROM ir_module_module",)): [{"name": a} for a in apps],
        }
        compare = Compare(FakeRunner(extra), tmp_path)
        compare.enterprise = {"mrp_workorder"}
        return compare.users()

    assert result(["pan_shop_floor"], *both)["ok"]
    assert "rights added" in result(["pan_quality"], *both)["detail"]
    assert "rights added" in result(["pan_shop_floor"], *both, "mrp.group_mrp_user")["detail"]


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


def test_check8_apps(tmp_path):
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


def by_number(checks):
    return {c["n"]: c for c in checks}


def test_quality_returns_every_check(tmp_path):
    log = tmp_path / "18.0-19.0.log"
    log.write_text("")
    checks = quality(FakeRunner({}), tmp_path, [log])
    assert [c["n"] for c in checks] == [1, 2, 3, 4, 5, 6, 7, 8, 13, 9, 14, 10]
    assert set(checks[0]) == {"n", "name", "ok", "detail"}
    checks = by_number(checks)
    assert checks[9]["ok"] and checks[9]["attention"] == []
    assert checks[10]["ok"] is None and checks[10]["detail"] == "not run in v1"
    json.dumps(checks)


def test_check1_move_into_a_model_new_in_the_target(tmp_path):
    assert MOVES["mail.channel"] == "discuss.channel"
    ref = {"res.partner": 1, "mail.channel": 5}
    lost = Compare(runner_for(ref, {"res.partner": 1, "discuss.channel": 3}), tmp_path).records()
    assert not lost["ok"] and "discuss.channel 5 to 3 (from mail.channel)" in lost["detail"]
    kept = Compare(runner_for(ref, {"res.partner": 1, "discuss.channel": 5}), tmp_path).records()
    assert kept["ok"] and "moved by the hop: discuss.channel 5 to 5" in kept["detail"]


def test_checks_run_with_their_own_timeout(tmp_path):
    r = runner_for({"res.partner": 1}, {"res.partner": 1})
    Compare(r, tmp_path).records()
    assert r.timeouts and set(r.timeouts) == {compare.CHECK_TIMEOUT_MS}
    assert compare.CHECK_TIMEOUT_MS >= 30 * 60 * 1000


def test_check1_big_tables_are_counted_alone(tmp_path):
    models = {"res.partner": 1, "mail.message": 2, "sale.order": 3}
    r = runner_for(models, models)
    sizes = {"res_partner": 10, "mail_message": 5e7, "sale_order": 20}
    for db in ("ref", "work"):
        r.answers[(db, ("pg_class",))] = [{"t": t, "r": n} for t, n in sizes.items()]
    assert Compare(r, tmp_path).records()["ok"]
    counts_sql = [s for db, s in r.seen if db == "ref" and "count(*) AS n" in s]
    assert len(counts_sql) == 2
    alone = [s for s in counts_sql if "'mail.message' AS model" in s]
    assert len(alone) == 1 and "UNION ALL" not in alone[0]


class TimingOut(FakeRunner):
    def query(self, job_dir, db, sql, limit=50, timeout_ms=60_000):
        if "FROM res_users" in sql:
            raise RunError("query_timeout", "canceling statement due to statement timeout")
        return super().query(job_dir, db, sql, limit, timeout_ms)


def test_a_check_that_times_out_is_not_a_failure(tmp_path):
    log = tmp_path / "18.0-19.0.log"
    log.write_text("")
    checks = quality(TimingOut({}), tmp_path, [log])
    assert checks[5] == {
        "n": 6, "name": "Users, groups and companies", "ok": None, "detail": "check_timeout"
    }  # fmt: skip
    assert checks[7]["name"] == "Apps installed"


def test_a_check_whose_query_fails_leaves_the_others_and_never_passes(tmp_path, caplog):
    class Refused(FakeRunner):
        def query(self, job_dir, db, sql, limit=50, timeout_ms=60_000):
            if "FROM res_users" in sql:
                raise RunError("query_failed", "a customer's value")
            return super().query(job_dir, db, sql, limit, timeout_ms)

    (tmp_path / "18.0-19.0.log").write_text("")
    checks = quality(Refused({}), tmp_path, [tmp_path / "18.0-19.0.log"])
    assert (checks[5]["ok"], checks[5]["detail"]) == (None, "check_failed")
    assert checks[7]["name"] == "Apps installed"
    assert "check 6" in caplog.text and "a customer's value" not in caplog.text


def test_other_runner_errors_still_raise(tmp_path):
    class Broken(FakeRunner):
        def query(self, *a, **k):
            raise RunError("no_such_db", "boom")

    with pytest.raises(RunError):
        quality(Broken({}), tmp_path, [])


def test_check5_drills_down_by_range_and_caps_it(tmp_path):
    n = compare_files.MAX_BUCKETS + 3
    extra = {
        ("ref", ("md5(string_agg",)): [{"b": i, "n": 1, "h": "x"} for i in range(n)],
        ("work", ("md5(string_agg",)): [{"b": i, "n": 1, "h": "y"} for i in range(n)],
        ("*", ("AS c FROM ir_attachment",)): [],
        ("*", ("pg_class",)): [{"t": "ir_attachment"}],
    }
    r = FakeRunner(extra)
    result = Compare(r, tmp_path).attachments()
    drills = [s for db, s in r.seen if db == "ref" and "AS c FROM ir_attachment" in s]
    assert len(drills) == compare_files.MAX_BUCKETS
    assert f"t.id >= {compare_files.BUCKET} AND t.id < {2 * compare_files.BUCKET}" in drills[1]
    assert "id / " not in drills[1]
    assert result["ok"] is None and "3 more ranges" in result["detail"]


def test_check7_reads_a_log_in_one_pass(tmp_path, monkeypatch):
    log = tmp_path / "18.0-19.0.log"
    log.write_text("x 1 ERROR db a\n" * 5 + "x 1 WARNING db b\n" * 2)
    monkeypatch.setattr(type(log), "read_text", lambda *a, **k: pytest.fail("read whole"))
    result = Compare.log([log])
    assert result["detail"].startswith("5 error lines, 2 warnings in 1 hop logs")


def test_check1_a_partial_move_is_not_counted(tmp_path):
    ref = {"res.partner": 1, "stock.valuation.layer": 5}
    r = runner_for(ref, {"res.partner": 1, "product.value": 1})
    result = Compare(r, tmp_path).records()
    assert result["ok"] and "product.value 1 (part of stock.valuation.layer)" in result["detail"]


def test_check1_assets_openupgrade_adds_itself_are_explained(tmp_path):
    def runner(after):
        r = runner_for({"ir.asset": 1}, {"ir.asset": after})
        ours = {("ref", ("palette",)): [{"n": 0}], ("work", ("palette",)): [{"n": 2}]}
        r.answers = {**ours, **r.answers}  # the first that fits answers
        return r

    result = Compare(runner(3), tmp_path).records()
    assert result["ok"] and "ir.asset 1 to 3 (added by OpenUpgrade)" in result["detail"]
    assert not Compare(runner(4), tmp_path).records()["ok"]


def test_check1_counts_no_vat_box_tags(tmp_path):
    r = runner_for({"account.account.tag": 1}, {"account.account.tag": 1})
    Compare(r, tmp_path).records()
    assert any("applicability IS DISTINCT FROM 'taxes'" in sql for _, sql in r.seen)


def with_ids(model, ref, work, all_ref, all_work, extra=None):
    """A runner where `model` has these customer's ids and these ids in all."""
    table = model.replace(".", "_")

    def ids(mine, every):
        def answer(sql):
            if "WHERE t.id IN (" in sql:
                asked = {int(i) for i in sql.split("IN (")[1].split(")")[0].split(",")}
                return [{"id": i} for i in sorted(asked & set(every))]
            return [{"id": i} for i in mine]

        return answer

    r = runner_for({model: len(ref)}, {model: len(work)})
    words = (f'SELECT t.id FROM "{table}" t',)
    per_range = ("AS b, CAST(bit_xor", f'FROM "{table}" t')
    r.answers = {
        ("ref", per_range): [{"b": 0, "h": str(ref)}],
        ("work", per_range): [{"b": 0, "h": str(work)}],
        **(extra or {}),
        ("ref", words): ids(ref, all_ref),
        ("work", words): ids(work, all_work),
        **r.answers,
    }
    return r


def test_check1_records_that_only_gained_an_xml_id_are_not_lost(tmp_path):
    r = with_ids("account.journal", [1, 2], [], [1, 2], [1, 2])
    result = Compare(r, tmp_path).records()
    assert result["ok"] and "account.journal 2 to 0 (the same records" in result["detail"]


def test_check1_a_record_really_gone_still_fails(tmp_path):
    r = with_ids("account.journal", [1, 2], [], [1, 2], [1])
    assert not Compare(r, tmp_path).records()["ok"]


def test_check1_new_records_fail_unless_odoo_makes_them_itself(tmp_path):
    r = with_ids("res.partner", [1], [1, 9], [1], [1, 9])
    assert not Compare(r, tmp_path).records()["ok"]
    r = with_ids("ir.sequence", [1], [1, 9], [1], [1, 9])
    result = Compare(r, tmp_path).records()
    assert result["ok"] and "ir.sequence 1 to 2 (1 made by the hop)" in result["detail"]


@pytest.mark.parametrize("schedule_left, ok", [([], True), ([2], False)])
def test_check1_lines_that_went_with_a_module_schedule(tmp_path, schedule_left, ok):
    model = "resource.calendar.attendance"
    extra = {
        ("ref", ("AS parent",)): [{"id": 5, "parent": 2}],
        ("work", ('FROM "resource_calendar" t',)): [{"id": i} for i in schedule_left],
    }
    r = with_ids(model, [4, 5], [4], [4, 5], [4], extra)
    assert Compare(r, tmp_path).records()["ok"] is ok


@pytest.mark.parametrize("of_warehouse, ok", [([9, 10], True), ([9], False)])
def test_check1_new_operation_types_must_be_the_ones_the_hop_makes(tmp_path, of_warehouse, ok):
    extra = {("work", ("xdock_type_id",)): [{"id": i} for i in of_warehouse]}
    r = with_ids("stock.picking.type", [1], [1, 9, 10], [1], [1, 9, 10], extra)
    result = Compare(r, tmp_path).records()
    assert result["ok"] is ok
    assert ("stock.picking.type 1 to 3 (2 made by the hop)" in result["detail"]) is ok
