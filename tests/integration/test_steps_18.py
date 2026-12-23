"""The four steps of 17.0 to 18.0 against a real PostgreSQL, on the few columns they read.

OOM_DOCKER=1 pytest tests/integration/test_steps_18.py   (about ten seconds)
"""

import json
import os

import pytest

from odoo_open_migrate import deviations

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]
STEPS = {d.name: d.sql() for d in deviations.for_hop("17.0 to 18.0")}


def run(sql, text):
    proc = sql(text)
    assert proc.returncode == 0, proc.stderr
    return proc


def value(sql, text):
    return json.loads(run(sql, text).stdout or "null")


@pytest.mark.parametrize("name", STEPS)
def test_a_step_does_nothing_without_its_app(sql, name):
    assert "NOTICE" not in run(sql, STEPS[name]).stderr


PAYMENTS = """
CREATE TABLE account_journal (id int, type text);
INSERT INTO account_journal VALUES (1, 'bank'), (2, 'cash'), (3, 'general');
CREATE TABLE account_account (id int, account_type text);
INSERT INTO account_account VALUES (1, 'asset_receivable'), (2, 'asset_current');
CREATE TABLE account_move (id int, journal_id int, move_type text, payment_state text);
CREATE TABLE account_move_line (id int, move_id int, account_id int);
CREATE TABLE account_partial_reconcile (debit_move_id int, credit_move_id int);
CREATE TABLE account_payment (id int, move_id int, journal_id int, state text, is_matched bool);
INSERT INTO account_move VALUES
  (1, 1, 'entry', 'not_paid'), (2, 2, 'entry', 'not_paid'), (3, 1, 'entry', 'not_paid'),
  (4, 1, 'entry', 'not_paid'), (5, 1, 'entry', 'not_paid'), (6, 1, 'entry', 'not_paid'),
  (14, 3, 'out_invoice', 'paid'), (15, 3, 'out_invoice', 'partial');
INSERT INTO account_move_line VALUES (4, 4, 1), (5, 5, 1), (14, 14, 1), (15, 15, 1);
INSERT INTO account_partial_reconcile VALUES (14, 4), (14, 5), (15, 5);
-- 1 and 2: a transfer, each in the other's journal. 3: matched with the bank.
-- 4: its invoice is paid. 5: one of its two invoices is not. 6: cancelled.
INSERT INTO account_payment VALUES (1, 1, 2, 'in_process', false), (2, 2, 1, 'in_process', false),
  (3, 3, 1, 'in_process', true), (4, 4, 1, 'in_process', false),
  (5, 5, 1, 'in_process', false), (6, 6, 1, 'canceled', true);
"""


def test_payments_get_the_journal_and_state_of_their_entry(sql):
    run(sql, PAYMENTS)
    query = "SELECT json_object_agg(id, journal_id || ' ' || state) FROM account_payment"
    for _ in range(2):
        run(sql, STEPS["payments_18"])
        assert value(sql, query) == {
            "1": "1 in_process",
            "2": "2 in_process",
            "3": "1 paid",
            "4": "1 paid",
            "5": "1 in_process",
            "6": "1 canceled",
        }


MOVES = """
CREATE TABLE stock_move (id int, state text, {repair}
  openupgrade_legacy_18_0_location_dest_id int, location_dest_id int);
INSERT INTO stock_move (id, state, openupgrade_legacy_18_0_location_dest_id, location_dest_id)
VALUES (1, 'done', 7, 8), (2, 'assigned', 5, 4), (3, 'done', 8, 8), (4, 'confirmed', 7, 15);
"""


@pytest.mark.parametrize("repair", [True, False])
def test_done_and_repair_moves_keep_their_destination(sql, repair):
    run(sql, MOVES.format(repair="repair_line_type text," if repair else ""))
    if repair:
        run(sql, "UPDATE stock_move SET repair_line_type = 'remove' WHERE id = 4")
    run(sql, STEPS["stock_dest_18"])
    # 2 is a delivery in steps, still to do: the split of OpenUpgrade stays.
    want = {"1": 7, "2": 4, "3": 8, "4": 7 if repair else 15}
    assert value(sql, "SELECT json_object_agg(id, location_dest_id) FROM stock_move") == want


PROPERTIES = """
CREATE TABLE res_company (id int);
INSERT INTO res_company VALUES (1), (2);
CREATE TABLE ir_model_fields (id int, model text, name text, ttype text, relation text,
  company_dependent bool);
INSERT INTO ir_model_fields VALUES
  (1, 'res.partner', 'term', 'many2one', 'some.term', true),
  (2, 'res.partner', 'credit', 'float', NULL, true),
  (3, 'res.partner', 'gone', 'char', NULL, true),
  (4, 'res.partner', 'property_product_pricelist', 'many2one', 'some.term', false),
  (5, 'res.partner', 'specific_property_product_pricelist', 'many2one', 'some.term', true),
  (6, 'res.partner', 'flag', 'boolean', NULL, true);
CREATE TABLE some_term (id int);
INSERT INTO some_term VALUES (10), (11);
CREATE TABLE res_partner (id int, term jsonb, credit jsonb, flag jsonb,
  specific_property_product_pricelist jsonb);
INSERT INTO res_partner (id, term) VALUES (1, '{"1": 11}'), (2, NULL);
CREATE TABLE ir_default (id serial, field_id int, user_id int, company_id int, condition text,
  json_value text, create_uid int, write_uid int, create_date timestamp, write_date timestamp);
INSERT INTO ir_default (field_id, company_id, json_value) VALUES (1, 1, '11');
CREATE TABLE ir_property (id serial, fields_id int, res_id text, company_id int,
  value_reference text, value_float float, value_integer int, value_text text,
  value_datetime timestamp);
INSERT INTO ir_property (fields_id, res_id, company_id, value_reference) VALUES
  (1, 'res.partner,1', NULL, 'some.term,10'),  -- for all companies; company 1 has its own
  (1, 'res.partner,2', 1, 'some.term,99'),     -- the term is deleted
  (1, 'res.partner,2', 2, NULL),               -- emptied by hand
  (1, NULL, 1, 'some.term,10'), (1, NULL, 2, 'some.term,10'),
  (4, 'res.partner,1', NULL, 'some.term,10'), (4, NULL, 1, 'some.term,10');
INSERT INTO ir_property (fields_id, res_id, company_id, value_float)
  VALUES (2, 'res.partner,2', NULL, 5), (2, 'res.partner,2', 2, 7.5), (2, 'res.partner,9', 1, 1);
INSERT INTO ir_property (fields_id, res_id, company_id, value_integer)
  VALUES (6, 'res.partner,2', 1, 0), (6, 'res.partner,2', 2, 1);
INSERT INTO ir_property (fields_id, res_id, company_id, value_text)
  VALUES (3, 'res.partner,1', 1, 'the app is not there');
"""


def test_missing_company_values_are_filled_and_the_rest_is_left(sql):
    run(sql, PROPERTIES)
    for _ in range(2):
        run(sql, STEPS["company_values_18"])
        assert value(sql, "SELECT json_agg(p ORDER BY id) FROM res_partner p") == [
            {
                "id": 1,
                "term": {"1": 11, "2": 10},
                "credit": None,
                "flag": None,
                "specific_property_product_pricelist": {"1": 10, "2": 10},
            },
            {
                "id": 2,
                "term": {"2": None},
                "credit": {"1": 5, "2": 7.5},
                "flag": {"1": False, "2": True},
                "specific_property_product_pricelist": None,
            },
        ]
        defaults = (
            "SELECT json_agg(json_build_array(field_id, company_id, json_value)) FROM ir_default"
        )
        assert value(sql, defaults) == [[1, 1, "11"], [1, 2, "10"]]


ORDERS = """
CREATE TABLE account_analytic_account (id int);
INSERT INTO account_analytic_account VALUES (5);
CREATE TABLE sale_order (id int, state text, analytic_account_id int);
INSERT INTO sale_order VALUES (1, 'sale', 5), (2, 'cancel', 5), (3, 'sale', NULL);
CREATE TABLE sale_order_line (id int, order_id int, display_type text, invoice_status text,
  analytic_distribution jsonb);
INSERT INTO sale_order_line VALUES
  (1, 1, NULL, 'to invoice', NULL), (2, 1, NULL, 'no', '{"6": 50}'),
  (3, 1, NULL, 'invoiced', NULL), (4, 1, 'line_note', 'no', NULL),
  (5, 1, NULL, 'no', '{"5": 20}'), (6, 2, NULL, 'no', NULL), (7, 3, NULL, 'no', NULL);
"""


def test_open_order_lines_get_the_account_of_their_order(sql):
    run(sql, ORDERS)
    run(sql, STEPS["sale_analytic_18"])
    query = "SELECT json_object_agg(id, analytic_distribution) FROM sale_order_line"
    assert value(sql, query) == {
        "1": {"5": 100},
        "2": {"5": 100, "6": 50},
        "3": None,
        "4": None,
        "5": {"5": 120},  # as 17.0 adds it up
        "6": None,
        "7": None,
    }
