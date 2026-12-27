"""Check 13 on the taxes that Dutch Bookkeeping corrects: only its own three may differ, only on
the taxes of the Dutch chart, and the report names each with its boxes.

OOM_DOCKER=1 pytest tests/integration/test_compare_taxes_sql.py   (about ten seconds)
"""

import json
import os
from types import SimpleNamespace

import pytest

from odoo_open_migrate.compare_taxes import Taxes

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]

# 1 and 2 are of the Dutch chart, 3 the customer made, 4 is another country's.
BEFORE = """
CREATE SCHEMA ref; SET search_path = ref;
CREATE TABLE res_company (id int, parent_id int, name text);
INSERT INTO res_company VALUES (1, NULL, 'One'), (2, NULL, 'Two');
CREATE TABLE account_tax (id int, company_id int, name jsonb);
INSERT INTO account_tax VALUES (1, 1, '{"en_US": "21% ST O"}'), (2, 1, '{"en_US": "0% EX"}'),
  (3, 1, '{"en_US": "Ours"}'), (4, 2, '{"en_US": "20%"}');
CREATE TABLE ir_model_data (module text, name text, model text, res_id int);
INSERT INTO ir_model_data VALUES ('account', '1_btw_overig', 'account.tax', 1),
  ('account', '1_btw_X1', 'account.tax', 2), ('account', '2_tva_20', 'account.tax', 4);
CREATE TABLE account_tax_repartition_line (id int, tax_id int);
INSERT INTO account_tax_repartition_line VALUES (10, 1), (11, 1), (20, 2), (30, 3), (40, 4);
CREATE TABLE account_account_tag (id int, name jsonb);
INSERT INTO account_account_tag VALUES (1, '{"en_US": "1a (omzet)"}'),
  (2, '{"en_US": "1c (omzet)"}'),
  (3, '{"en_US": "3a (omzet)"}');
CREATE TABLE account_account_tag_account_tax_repartition_line_rel (
  account_tax_repartition_line_id int, account_account_tag_id int);
INSERT INTO account_account_tag_account_tax_repartition_line_rel VALUES (10, 2), (11, 2), (20, 3),
  (30, 2), (40, 2);
CREATE TABLE account_tax_alternatives (dest_tax_id int, src_tax_id int);
INSERT INTO account_tax_alternatives VALUES (2, 1);
CREATE SCHEMA work;
"""
COPY = "\n".join(
    f"CREATE TABLE work.{t} AS SELECT * FROM ref.{t};"
    for t in [
        "res_company",
        "account_tax",
        "ir_model_data",
        "account_tax_repartition_line",
        "account_account_tag",
        "account_account_tag_account_tax_repartition_line_rel",
        "account_tax_alternatives",
    ]
)
CORRECTED = """
UPDATE work.account_account_tag_account_tax_repartition_line_rel SET account_account_tag_id = 1
  WHERE account_tax_repartition_line_id IN (10, 11);
UPDATE work.account_tax_alternatives SET src_tax_id = 3;
"""
FIELDS = {
    "account.tax": {
        "original_tax_ids": {
            "link": "account_tax_alternatives", "a": "dest_tax_id", "b": "src_tax_id"
        }
    }
}  # fmt: skip


def look(sql, change="", opened=("pan_l10n_nl_books",), fields=FIELDS):
    done = sql(BEFORE + COPY + change)
    assert done.returncode == 0, done.stderr

    def q(db, text):
        out = sql(f"SET search_path = {db}; SELECT coalesce(json_agg(r), '[]') FROM ({text}) r")
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

    everything = SimpleNamespace(
        q=q, opened=lambda: set(opened), both=lambda *names: True,
        tables=lambda db: {"account_tax_alternatives", "account_fiscal_position_tax"},
    )  # fmt: skip
    return Taxes(everything, fields, FIELDS)


def test_each_corrected_tax_is_named_with_its_boxes(sql):
    taxes = look(sql, CORRECTED)
    assert taxes.linked("account.tax", "original_tax_ids") == {1, 2}
    assert taxes.linked("account.tax.repartition.line", "tag_ids") == {10, 11, 20}
    box, instead = taxes.attention()
    assert box["list"] == ["21% ST O: box 1c, now box 1a"]
    assert instead["list"] == ["0% EX: for 21% ST O, now for Ours"]
    assert box["what"] == "1 tax goes to another box of the VAT return"
    for item in (box, instead):
        assert item["first"] and not item["stops"]
        assert "Posted entries and past returns do not change" in item["detail"]


def test_a_tax_of_the_customer_or_of_another_country_may_not_differ(sql):
    taxes = look(sql, CORRECTED)
    assert not {3, 4} & taxes.ids and not {30, 40} & taxes.lines
    assert taxes.linked("account.move.line", "tax_ids") == set()


def test_a_box_that_18_0_had_twice_is_the_same_box(sql):
    signs = (
        "UPDATE ref.account_account_tag "
        "SET name = jsonb_build_object('en_US', '+' || (name ->> 'en_US'));"
    )
    assert look(sql, signs).attention() == []


@pytest.mark.parametrize("opened", [(), ("pan_helpdesk",)])
def test_without_dutch_bookkeeping_no_tax_may_differ(sql, opened):
    taxes = look(sql, CORRECTED, opened)
    assert taxes.ids == set() and taxes.attention() == []


NEW = """
INSERT INTO work.account_tax VALUES (9, 1, '{"en_US": "0% EX S"}');
INSERT INTO work.ir_model_data VALUES ('account', '1_btw_X9', 'account.tax', 9);
INSERT INTO work.account_tax_alternatives VALUES (9, 1);
"""


def test_a_tax_that_came_is_named_with_what_it_replaces(sql):
    (came,) = look(sql, NEW).attention()
    assert came["what"] == "1 tax was added" and came["first"]
    assert came["list"] == ["0% EX S: no box, for 21% ST O"]


OLD = """
CREATE TABLE ref.account_fiscal_position_tax (tax_dest_id int, tax_src_id int);
INSERT INTO ref.account_fiscal_position_tax VALUES (2, {}), (NULL, 3);
"""


def test_from_18_0_what_a_tax_replaced_was_on_the_fiscal_position(sql):
    (item,) = look(sql, OLD.format(3), fields={}).attention()
    assert item["list"] == ["0% EX: for Ours, now for 21% ST O"]


def test_from_18_0_the_same_tax_replaced_is_no_change(sql):
    assert look(sql, OLD.format(1), fields={}).attention() == []
