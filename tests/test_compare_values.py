"""Check 13's rules, without a database (tests/integration/test_every_value_sql.py has one)."""

import json
from types import SimpleNamespace

import pytest

from odoo_open_migrate import compare, compare_known, compare_links, deviations
from odoo_open_migrate.compare_look import ranges, windows, without
from odoo_open_migrate.compare_types import same
from odoo_open_migrate.runner import RunError


@pytest.mark.parametrize(
    "old, new, equal",
    [
        ("5.0", "5", True),
        ("5", "50", False),
        ("", "", True),
        ("a", "", False),
        ("Dear all", "<p>Dear  all</p>", True),
        ("Dear all", "<p>Dear you</p>", False),
        ('{"en_US": "Tax"}', '{"en_US": "Tax", "nl_NL": "Btw"}', True),
        ('{"en_US": "Tax", "nl_NL": "Btw"}', '{"en_US": "Tax"}', False),
        ("Mine", "Mine\x1fVan mij", True),
        ("Mine", "Yours\x1fVan jou", False),
    ],
)
def test_two_values_that_say_the_same(old, new, equal):
    assert same(old, new) is equal


def test_ids_left_out_become_ranges():
    assert ranges({5, 1, 2, 3}) == [(1, 3), (5, 5)]
    assert without({1, 2, 9}) == "t.id NOT BETWEEN 1 AND 2 AND t.id <> 9"
    many = set(range(0, 10_000, 2))
    cut = windows(many)
    assert cut[0][0] == 0 and cut[-1][1] is None and len(cut) == 4


@pytest.mark.parametrize("hop", ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"])
def test_every_known_difference_names_a_table_and_a_column(hop):
    one = compare_known.for_hops([hop])
    for table, column in [*one.allow, *one.sql, *one.dropped, *one.chart]:
        assert table and "." not in table, (table, column)


def test_the_rules_of_every_hop_on_the_way_count():
    both = compare_known.for_hops(["16.0 to 17.0", "17.0 to 18.0"])
    for hop in ("16.0 to 17.0", "17.0 to 18.0"):
        assert compare_known.for_hops([hop]).allow.keys() <= both.allow.keys()


def test_only_the_top_of_a_menu_may_lose_its_address():
    rule = compare_known.for_hops(["18.0 to 19.0"]).allow["website_menu", "url"]
    assert rule("/default-main-menu", "#") and rule("", "/contactus") and rule("/shop", "/shop")
    assert not rule("/shop", "#") and not rule("/default-main-menu", "/shop")


class Runner:
    def __init__(self):
        self.oid, self.looked = "7", 0

    def query(self, job_dir, db, sql, limit=0, timeout_ms=0):
        return [{"o": self.oid}]

    def screens(self, job_dir, target, addons, gone):
        self.looked += 1
        return {"views": [{"id": self.looked}]}


def test_the_screens_are_opened_once_for_one_result(tmp_path):
    """The look adjusts views: a second one, after a restart, would not name them any more."""
    runner = Runner()
    first = compare.Compare(runner, tmp_path).seen()
    again = compare.Compare(runner, tmp_path)
    assert again.seen_before() == first == again.seen()
    assert runner.looked == 1
    runner.oid = "8"  # the hop ran again, on a new `work`
    new = compare.Compare(runner, tmp_path)
    assert new.seen_before() is None and new.seen() != first
    assert json.loads((tmp_path / compare.SEEN).read_text())["work"] == "8"


def test_an_answer_too_big_to_read_is_an_unfinished_check():
    assert compare.NOT_FINISHED["query_too_big"] == "check_too_big"


def test_what_odoo_changed_by_itself_is_named():
    values = SimpleNamespace(
        links_made={"product_taxes_rel": {4, 5}, "discuss_channel_member": {6}},
        renamed={
            ("account_fiscal_position", "name"): [("Inside", "Domestic")],
            ("account_tax_group", "name"): [
                ('{"en_US": "BTW 9%", "nl_NL": "9%"}', '{"en_US": "VAT 9%"}')
            ],
        },
    )
    taxes, names, groups = compare_links._by_the_hop(values)
    assert taxes["what"] == "2 products got a customer tax of another company"
    assert names["detail"] == 'Odoo wrote its own names again: "Inside" is "Domestic".'
    assert groups["detail"] == 'Odoo wrote its own names again: "BTW 9%" is "VAT 9%".'


def test_a_tax_group_of_the_chart_that_got_odoos_name_again_is_named():
    """From 16.0 the Dutch chart comes back as "VAT 21%" where it was "BTW 21%"."""
    from odoo_open_migrate import compare_known
    from odoo_open_migrate.compare_values import Values

    values = Values.__new__(Values)
    values.known, values.opened, values.renamed = compare_known.for_hops(["16.0 to 17.0"]), None, {}
    values.went_ids, values.ref = {}, SimpleNamespace(fields={"account.tax.group": {}})
    values._chart = lambda model: {2}  # 9 is the customer's own group
    table = SimpleNamespace(name="account_tax_group", model="account.tax.group", untouched=set())
    differ = {2: ("BTW 21%", "VAT 21%"), 9: ("Ours", "Theirs")}
    assert values._not_known(table, "name", differ, None) == [9]
    assert values.renamed == {("account_tax_group", "name"): [("BTW 21%", "VAT 21%")]}


class Company:
    """One partner's payment term: 3 for company 1, and what the new version has."""

    def __init__(self, now, default=None):
        self.now, self.default = now, default

    def q(self, db, sql):
        if db == "ref":
            return [{"id": 6, "c": 1, "v": "3"}]
        if "ir_default" in sql:
            return [{"c": None, "v": self.default}] if self.default else []
        return [{"id": 6, "c": "1", "v": self.now[0]}] if self.now else []


@pytest.mark.parametrize(
    "now, default, wrong",
    [
        (["3"], None, set()),
        ([], "3", set()),  # what everybody has is not written on the record
        ([], None, {6}),
        ([None], "3", {6}),  # empty on purpose is not the default
        (["4"], None, {6}),
    ],
)
def test_a_value_per_company(now, default, wrong):
    values = SimpleNamespace(cmp=Company(now, default))
    f = {"model": "res.partner", "name": "property_payment_term_id", "type": "many2one"}
    found = compare_links._company_values(values, f, "res_partner", f["name"], 0, [1])
    assert found == wrong


def test_a_batch_too_big_to_answer_is_asked_in_halves():
    from odoo_open_migrate.compare_values import Values

    class Cmp:
        def q(self, db, sql):
            if sql.count("SELECT") > 1 or "big" in sql:
                raise RunError("query_too_big", "")
            return [{"k": sql.split("'")[1], "v": 1}]

    values = Values.__new__(Values)
    values.cmp = Cmp()
    out = values.many(SimpleNamespace(db="ref"), {"a": "1 AS v", "big": "1 AS v", "c": "1 AS v"})
    assert out == {"a": 1, "big": None, "c": 1}


@pytest.mark.parametrize(
    "name", ["leave_hours_17", "leave_days_18", "pos_tokens_18", "one_number_19"]
)
def test_a_step_found_by_the_checks_is_registered(name):
    (step,) = [d for d in deviations.ALL if d.name == name]
    assert step.sql() and step.why
