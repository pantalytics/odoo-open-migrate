"""The steps of 18.0 to 19.0 besides the VAT tags, against a real PostgreSQL.

On the few columns each one reads; docs/spikes/hop_18_19.md has them on a whole database.
OOM_DOCKER=1 pytest tests/integration/test_steps_18_19_sql.py   (about ten seconds)
"""

import os

import pytest
from test_tax_tags_sql import value

from odoo_open_migrate import deviations

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]
STEPS = {d.name: d for d in deviations.for_hop("18.0 to 19.0")}


def ok(sql, *parts):
    for part in parts:
        proc = sql(part)
        assert proc.returncode == 0, proc.stderr
    return proc.stderr


@pytest.mark.parametrize("name", [n for n in STEPS])
def test_a_step_does_nothing_on_a_database_it_does_not_concern(sql, name):
    for text in (STEPS[name].pre_sql(), STEPS[name].sql()):
        if text:
            assert "WARNING" not in ok(sql, text)


STOCK = """
CREATE TABLE stock_valuation_layer (stock_move_id int, value numeric, quantity numeric,
  remaining_qty numeric, remaining_value numeric);
CREATE TABLE stock_move (id int, product_id int, company_id int, value numeric, is_in bool,
  is_out bool);
CREATE TABLE product_product (id int, product_tmpl_id int);
CREATE TABLE product_template (id int, categ_id int);
CREATE TABLE product_category (id int, property_cost_method jsonb);
CREATE TABLE ir_model_fields (id int, model text, name text);
CREATE TABLE ir_default (field_id int, company_id int, user_id int, condition text,
  json_value text);
INSERT INTO product_category VALUES (1, '{"1": "fifo"}'), (2, '{"1": "average"}'), (3, NULL);
INSERT INTO product_template VALUES (1, 1), (2, 2), (3, 3);
INSERT INTO product_product VALUES (1, 1), (2, 2), (3, 3);
INSERT INTO stock_move SELECT n, n % 10, 1, v, v > 0, v < 0
  FROM (VALUES (1, 100), (11, -40), (2, 100), (12, -40), (3, 100)) m (n, v);
INSERT INTO stock_valuation_layer VALUES (1, 100, 10, 5, 70), (11, -40, -4, 0, 0),
  (2, 100, 10, 5, 70), (12, -40, -4, 0, 0), (3, 100, 10, 5, 70), (NULL, 20, 0, NULL, NULL);
"""
VALUES = "SELECT json_object_agg(id, round(value, 2)) FROM stock_move"


def test_goods_that_leave_have_a_positive_value(sql):
    step = STEPS["stock_value_19"].sql()
    ok(sql, STOCK, step)
    # A revalued receipt counts on for FIFO only: average has the cost price for that.
    want = {"1": 140, "11": 40, "2": 100, "12": 40, "3": 100}
    assert value(sql, VALUES) == want
    ok(sql, step)
    assert value(sql, VALUES) == want
    fallback = """INSERT INTO ir_model_fields
        VALUES (1, 'product.category', 'property_cost_method');
      INSERT INTO ir_default VALUES (1, 1, NULL, NULL, '"fifo"')"""
    ok(sql, fallback, step)
    assert value(sql, VALUES) == {**want, "3": 140}


UOM = """
CREATE TABLE uom_uom (id int, relative_uom_id int, relative_factor numeric, factor numeric,
  parent_path text, openupgrade_legacy_19_0_factor float8, openupgrade_legacy_19_0_category_id int,
  openupgrade_legacy_19_0_uom_type text);
INSERT INTO uom_uom VALUES
  (1, NULL, 1, 1, '1/', 1, 1, 'reference'), (2, 1, 12, 12, '1/2/', 1.0 / 12, 1, 'bigger'),
  (3, 1, 0.1, 0.1, '1/3/', 0.1, 1, 'bigger'), (4, NULL, 1, 0.04, '4/', 0.04, 1, 'bigger'),
  (5, 1, 0.0166667, 0.0166667, '1/5/', 60, 1, 'smaller'),
  (6, 3, 5, 0.5, '1/3/6/', NULL, NULL, NULL);
"""


def test_units_keep_their_size(sql):
    step = STEPS["uom_factor_19"].sql()
    said = ok(sql, UOM, step)
    assert "2 units of measure" in said
    sizes = "SELECT json_object_agg(id, round(factor, 5)) FROM uom_uom"
    want = {"1": 1, "2": 12, "3": 10, "4": 25, "5": 0.01667, "6": 50}  # 6: five boxes of 10
    assert value(sql, sizes) == want
    assert value(sql, "SELECT to_json(parent_path) FROM uom_uom WHERE id = 4") == "1/4/"
    assert "0 units of measure" in ok(sql, step)


def test_a_unit_its_reference_hangs_on_stops(sql):
    under = """UPDATE uom_uom SET relative_uom_id = 3, relative_factor = 1, factor = 0.1,
      parent_path = '3/1/' WHERE id = 1;
      UPDATE uom_uom SET relative_uom_id = NULL, parent_path = '3/' WHERE id = 3;"""
    ok(sql, UOM, under)
    proc = sql(STEPS["uom_factor_19"].sql())
    assert proc.returncode != 0 and "would change size, ids: 3" in proc.stderr


def test_options_count_for_nothing_and_their_quantity_is_kept(sql):
    step = STEPS["sale_options_19"].pre_sql()
    ok(sql, "CREATE TABLE sale_order_option AS SELECT 1 AS id, 2.0 AS quantity", step, step)
    row = "SELECT json_build_array(quantity, oom_quantity) FROM sale_order_option"
    assert value(sql, row) == [0, 2.0]


def test_purchase_orders_are_locked_as_they_were(sql):
    ok(
        sql,
        "CREATE TABLE purchase_order (id int, state text);"
        "INSERT INTO purchase_order VALUES (1, 'done'), (2, 'draft'), (3, 'purchase')",
        STEPS["purchase_lock_19"].pre_sql(),
        "ALTER TABLE purchase_order ADD COLUMN locked bool;"  # what OpenUpgrade does
        "UPDATE purchase_order SET locked = id > 1, state = replace(state, 'done', 'purchase')",
        STEPS["purchase_lock_19"].sql(),
    )
    locked = "SELECT json_object_agg(id, locked) FROM purchase_order"
    assert value(sql, locked) == {"1": True, "2": False, "3": False}
    ok(sql, STEPS["purchase_lock_19"].sql())  # its column is gone: nothing to do


def test_an_exchange_entry_moves_to_a_free_partial(sql):
    ok(
        sql,
        "CREATE TABLE account_full_reconcile (id int, exchange_move_id int);"
        "CREATE TABLE account_partial_reconcile (id int, full_reconcile_id int,"
        " exchange_move_id int);"
        "INSERT INTO account_full_reconcile VALUES (1, 71), (2, 72), (3, 73), (4, NULL);"
        "INSERT INTO account_partial_reconcile VALUES (1, 1, NULL), (2, 1, NULL),"
        " (3, 2, 72), (4, 2, NULL), (5, 3, 99), (6, 4, NULL)",
        STEPS["exchange_partial_19"].pre_sql(),
    )
    links = "SELECT json_object_agg(id, exchange_move_id) FROM account_partial_reconcile"
    want = {"1": None, "2": 71, "3": 72, "4": None, "5": 99, "6": None}
    assert value(sql, links) == want
    left = "SELECT count(exchange_move_id) FROM account_full_reconcile"
    assert value(sql, left) == 0
    kept = "SELECT json_agg(oom_exchange_move_id ORDER BY id) FROM account_full_reconcile"
    assert value(sql, kept) == [71, 72, 73, None]


HR = """
CREATE TABLE hr_department AS SELECT generate_series(1, 9) AS id;
CREATE TABLE hr_job AS SELECT generate_series(1, 9) AS id;
CREATE TABLE hr_employee (id int, active bool, current_version_id int);
CREATE TABLE hr_contract (id int, employee_id int, state text, kanban_state text, active bool,
  department_id int, job_id int, date_start date, date_end date);
INSERT INTO hr_employee VALUES (1, true), (2, true), (3, true), (4, true);
INSERT INTO hr_contract VALUES
  (1, 1, 'close', 'normal', true, 1, 1, '2020-01-01', '2022-12-31'),
  (2, 1, 'open', 'normal', true, 2, 2, '2023-01-01', NULL),
  (3, 1, 'cancel', 'normal', true, 2, 2, '2024-01-01', NULL),
  (4, 2, 'cancel', 'normal', true, 3, 3, '2024-01-01', '2024-12-31'),
  (5, 3, 'open', 'normal', true, 4, 4, '2024-01-01', NULL),
  (6, 3, 'draft', 'done', true, 5, 5, '2999-01-01', NULL),
  (7, 3, 'draft', 'normal', true, 5, 5, '2024-06-01', NULL),
  (8, 3, 'close', 'normal', false, 5, 5, '2024-07-01', NULL);
"""
# What OpenUpgrade makes of them: every contract active, with the present department and job.
HR_UPGRADED = """
ALTER TABLE hr_contract RENAME TO hr_version;
ALTER TABLE hr_version RENAME date_start TO contract_date_start;
ALTER TABLE hr_version RENAME date_end TO contract_date_end;
ALTER TABLE hr_version ADD date_version date;
UPDATE hr_version SET date_version = contract_date_start, active = true, department_id = 9,
  job_id = 9;
INSERT INTO hr_version (id, employee_id, active, date_version, contract_date_start)
  VALUES (9, 4, true, '2021-01-01', '2021-01-01');
UPDATE hr_employee SET current_version_id = (ARRAY[3, 4, 8, 9])[id];
"""


def test_a_contract_not_in_force_is_not_the_present_one(sql):
    step = STEPS["hr_contract_19"]
    ok(sql, HR, step.pre_sql(), HR_UPGRADED, step.sql())
    present = "SELECT json_object_agg(id, current_version_id) FROM hr_employee"
    assert value(sql, present) == {"1": 2, "2": 4, "3": 5, "4": 9}
    active = "SELECT json_agg(id ORDER BY id) FROM hr_version WHERE active"
    assert value(sql, active) == [1, 2, 4, 5, 6, 9]
    row = (
        "SELECT json_build_array(contract_date_start, contract_date_end, oom_date_end)"
        " FROM hr_version WHERE id = %s"
    )
    assert value(sql, row % 4) == [None, None, "2024-12-31"]  # never had a contract in force
    assert value(sql, row % 9)[0] == "2021-01-01"
    jobs = "SELECT json_object_agg(id, department_id) FROM hr_version WHERE id IN (1, 2, 6)"
    assert value(sql, jobs) == {"1": 1, "2": 9, "6": 5}  # the present one follows the employee


def test_a_link_between_enterprise_apps_no_longer_installs_itself(sql):
    tables = """
    CREATE TABLE ir_module_module (name text, state text, license text, auto_install bool);
    INSERT INTO ir_module_module VALUES ('planning_contract', 'uninstalled', 'OEEL-1', true),
      ('sale_crm', 'uninstalled', 'LGPL-3', true), ('sign', 'installed', 'OEEL-1', true),
      ('new', 'uninstalled', NULL, true);"""
    ok(sql, tables, STEPS["enterprise_links_19"].pre_sql())
    on = "SELECT json_agg(name ORDER BY name) FROM ir_module_module WHERE auto_install"
    assert value(sql, on) == ["new", "sale_crm", "sign"]


def test_a_fiscal_position_that_gives_another_tax_is_named(sql):
    old = [(1, 5, 50), (2, 5, None), (3, 6, 50), (4, 7, 70)]
    rows = ", ".join(str(r).replace("None", "NULL") for r in old)
    tables = f"""
    CREATE TABLE account_tax AS SELECT n AS id, true AS active FROM generate_series(1, 99) n;
    CREATE TABLE account_fiscal_position AS SELECT n AS id, true AS active
      FROM generate_series(1, 4) n;
    CREATE TABLE account_fiscal_position_tax (position_id int, tax_src_id int, tax_dest_id int);
    INSERT INTO account_fiscal_position_tax VALUES {rows};
    CREATE TABLE account_tax_alternatives AS SELECT DISTINCT tax_dest_id AS dest_tax_id,
      tax_src_id AS src_tax_id FROM account_fiscal_position_tax WHERE tax_dest_id IS NOT NULL;
    CREATE TABLE account_fiscal_position_account_tax_rel AS SELECT DISTINCT
      position_id AS account_fiscal_position_id, tax_dest_id AS account_tax_id
      FROM account_fiscal_position_tax WHERE tax_dest_id IS NOT NULL;"""
    said = ok(sql, tables, STEPS["fiscal_position_19"].sql())
    # 1 and 3 share tax 50, so each takes over the other's; 2 removed a tax; 4 is as it was.
    assert "WARNING:  fiscal_position_19:" in said and "3 fiscal positions, ids 1, 2, 3" in said
