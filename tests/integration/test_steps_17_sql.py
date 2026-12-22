"""The 16.0 to 17.0 steps in deviations/ against a real PostgreSQL, on the columns they read.

OOM_DOCKER=1 pytest tests/integration/test_steps_17_sql.py   (about ten seconds)
"""

import json
import os
import subprocess
import time
import uuid

import pytest

from odoo_open_migrate import deviations

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]
STEPS = {d.name: d for d in deviations.for_hop("16.0 to 17.0")}


@pytest.fixture(scope="module")
def server():
    name = f"oom-steps17-{uuid.uuid4().hex[:8]}"
    image = "mirror.gcr.io/library/postgres:16.16"
    run = ["docker", "run", "-d", "--rm", "--name", name, "-e", "POSTGRES_PASSWORD=x", image]
    subprocess.run(run, check=True, capture_output=True)
    try:
        for _ in range(60):
            probe = ["docker", "exec", name, "psql", "-h", "127.0.0.1", "-U", "postgres", "-c", ""]
            if subprocess.run([*probe], capture_output=True, env=os.environ).returncode == 0:
                break
            time.sleep(0.5)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def psql(server):
    db = f"t{uuid.uuid4().hex[:8]}"

    def run(sql, base=db):
        cmd = ["docker", "exec", server, "psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
        cmd += ["-U", "postgres", "-d", base, "--single-transaction", "-c", sql]
        out = subprocess.run(cmd, capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        return out.stdout.strip(), out.stderr

    subprocess.run(
        ["docker", "exec", server, "createdb", "-U", "postgres", db], check=True, timeout=60
    )
    return run


def rows(psql, sql):
    return json.loads(psql(f"SELECT json_agg(oom_r) FROM ({sql}) oom_r")[0])


def test_every_step_does_nothing_on_an_empty_database(psql):
    for step in STEPS.values():
        for sql in (step.pre_sql(), step.sql()):
            if sql:
                assert "WARNING" not in psql(sql)[1]


def test_open_transfers_hold_what_was_reserved_or_done(psql):
    psql("""
CREATE TABLE uom_uom (id int, category_id int, factor numeric, rounding numeric);
CREATE TABLE product_template (id int, type text, uom_id int);
CREATE TABLE product_product (id int, product_tmpl_id int);
CREATE TABLE stock_location (id int, usage text, company_id int);
CREATE TABLE stock_quant (id int, product_id int, location_id int, lot_id int, package_id int,
  owner_id int, quantity numeric, reserved_quantity numeric);
CREATE TABLE stock_move (id int, product_uom int, state text, quantity numeric, picked bool);
CREATE TABLE stock_move_line (id int, move_id int, picking_id int, product_id int, location_id int,
  lot_id int, package_id int, owner_id int, product_uom_id int, state text, qty_done numeric,
  reserved_qty float, reserved_uom_qty numeric, quantity numeric, quantity_product_uom float,
  picked bool);
INSERT INTO uom_uom VALUES (1, 1, 1, 0.01), (2, 1, 0.083333333333, 0.01);
INSERT INTO product_template VALUES (1, 'product', 1);
INSERT INTO product_product VALUES (1, 1), (2, 1);
INSERT INTO stock_location VALUES (8, 'internal', 1);
INSERT INTO stock_quant VALUES (1, 1, 8, NULL, NULL, NULL, 500, 53);
INSERT INTO stock_move SELECT n, CASE WHEN n IN (1, 3) THEN 2 ELSE 1 END, 'assigned', 0, false
  FROM generate_series(1, 5) n;
UPDATE stock_move SET state = 'done', quantity = 9 WHERE id = 4;
INSERT INTO stock_move_line VALUES
  (1, 1, 1, 1, 8, NULL, NULL, NULL, 2, 'assigned', 0, 24, 2, 24, 288, false),
  (2, 2, 2, 1, 8, NULL, NULL, NULL, 1, 'assigned', 2, 5, 5, 7, 7, false),
  (3, 3, 3, 1, 8, NULL, NULL, NULL, 2, 'assigned', 1, 24, 2, 25, 300, false),
  (4, 4, 4, 1, 8, NULL, NULL, NULL, 1, 'done', 9, 0, 0, 9, 9, true),
  (5, 5, 5, 2, 8, NULL, NULL, NULL, 1, 'confirmed', 3, 0, 0, 3, 3, false);
""")
    warned = psql(STEPS["open_transfers_17"].sql())[1]
    lines = rows(
        psql,
        "SELECT id, quantity::float q, quantity_product_uom::float p, picked "
        "FROM stock_move_line ORDER BY id",
    )
    assert [(r["q"], r["p"], r["picked"]) for r in lines] == [
        (2, 24, False),
        (2, 2, True),
        (1, 12, True),
        (9, 9, True),
        (3, 3, True),
    ]
    moves = rows(psql, "SELECT quantity::float q, picked FROM stock_move ORDER BY id")
    assert [r["q"] for r in moves] == [2, 2, 1, 9, 3]
    # 24 + 2 + 12 is held now; the done line never counted.
    assert float(psql("SELECT reserved_quantity FROM stock_quant")[0]) == 38
    assert "open_transfers_17: check these open transfers" in warned and "ids 5" in warned


def test_payment_terms_are_written_as_days(psql):
    psql("""
CREATE TABLE account_payment_term_line (id int, payment_id int, months int, days int,
  end_month bool, days_after int);
CREATE TABLE ir_property (value_reference text);
INSERT INTO ir_property VALUES ('account.payment.term,2');
INSERT INTO account_payment_term_line VALUES (1, 1, 0, 60, true, NULL), (2, 2, 2, 0, true, 10),
  (3, 3, 1, 15, true, NULL), (4, 4, 1, 0, true, NULL), (5, 5, 2, 0, NULL, NULL);
""")
    warned = psql(STEPS["payment_terms_17"].pre_sql())[1]
    lines = rows(
        psql, "SELECT months m, days d, days_after a FROM account_payment_term_line ORDER BY id"
    )
    assert [(r["m"], r["d"], r["a"]) for r in lines] == [
        (0, 60, 0),
        (0, 60, 10),
        (0, 45, 0),
        (1, 0, 0),
        (2, 0, None),
    ]
    assert warned.rstrip().splitlines()[0].endswith("ids 2")  # only a term in use


def test_a_tax_group_keeps_its_accounts(psql):
    psql("""
CREATE TABLE ir_model_fields (id int, model text, name text);
CREATE TABLE ir_property (fields_id int, company_id int, res_id text, value_reference text);
CREATE TABLE account_account (id int, company_id int);
CREATE TABLE account_tax_group (id int, company_id int, original_tax_group_id int,
  tax_payable_account_id int, tax_receivable_account_id int, advance_tax_payment_account_id int);
INSERT INTO ir_model_fields VALUES (1, 'account.tax.group', 'property_tax_payable_account_id');
INSERT INTO account_account VALUES (10, 1), (11, 1), (20, 2), (12, 1);
INSERT INTO ir_property VALUES (1, 1, NULL, 'account.account,10'),
  (1, 1, 'account.tax.group,5', 'account.account,11'),
  (1, 2, 'account.tax.group,5', 'account.account,20');
INSERT INTO account_tax_group VALUES (5, 1, NULL, 12), (6, 2, 5, NULL), (7, 1, NULL, NULL),
  (8, 1, NULL, 12);
""")
    step = STEPS["tax_group_accounts_17"]
    psql(step.pre_sql())
    psql("DELETE FROM ir_property")  # as the hop does
    psql(step.sql())
    got = rows(psql, "SELECT tax_payable_account_id a FROM account_tax_group ORDER BY id")
    assert [r["a"] for r in got] == [11, 20, 10, 12]
    assert psql("SELECT to_regclass('oom_tax_group_account')")[0] == ""


def test_closed_tasks_stay_closed_and_do_not_block(psql):
    psql("""
CREATE TABLE project_task (id int, is_closed bool, kanban_state text, state text);
CREATE TABLE task_dependencies_rel (task_id int, depends_on_id int);
INSERT INTO project_task VALUES (1, true, 'normal', '01_in_progress'),
  (2, false, 'done', '04_waiting_normal'), (3, false, 'normal', '01_in_progress'),
  (4, false, 'normal', '04_waiting_normal'), (5, true, 'blocked', '04_waiting_normal');
INSERT INTO task_dependencies_rel VALUES (2, 1), (4, 3), (5, 3);
""")
    psql(STEPS["project_tasks_17"].sql())
    states = rows(psql, "SELECT state s FROM project_task ORDER BY id")
    assert [r["s"] for r in states] == [
        "1_done",
        "03_approved",
        "01_in_progress",
        "04_waiting_normal",
        "1_canceled",
    ]


def test_an_automation_writes_its_value(psql):
    psql("""
CREATE TABLE ir_model_fields (id int, name text);
CREATE TABLE ir_server_object_lines (id int, server_id int, col1 int, value text,
  evaluation_type text);
CREATE TABLE ir_act_server (id int, old_ias_id int, state text, evaluation_type text,
  update_field_id int, value text, resource_ref text);
INSERT INTO ir_model_fields VALUES (1, 'function'), (2, 'category_id'), (3, 'name');
INSERT INTO ir_server_object_lines VALUES (1, 1, 1, 'Buyer', 'value'), (2, 1, 2, '7', 'value'),
  (3, 1, 2, '8', 'value'), (4, 2, 1, 'record.name', 'equation'), (5, 3, 1, 'x', 'value');
INSERT INTO ir_act_server VALUES (1, NULL, 'multi', NULL, NULL, NULL, NULL),
  (3, NULL, 'object_create', NULL, NULL, NULL, NULL),
  (11, 1, 'object_write', 'value', 1, NULL, NULL),
  (12, 1, 'object_write', 'value', 2, NULL, 'res.partner.category,7'),
  (13, 1, 'object_write', 'value', 2, NULL, 'res.partner.category,8'),
  (14, 2, 'object_write', 'equation', 1, 'record.name', NULL);
""")
    warned = psql(STEPS["server_actions_17"].sql())[1]
    got = rows(psql, "SELECT value v FROM ir_act_server WHERE id > 10 ORDER BY id")
    assert [r["v"] for r in got] == ["Buyer", "7", "8", "record.name"]
    assert "ids 3" in warned


def test_only_the_pdf_odoo_made_is_the_invoice(psql):
    psql("""
CREATE TABLE account_move (id int, name text, state text);
CREATE TABLE ir_attachment (id int, res_model text, res_id int, res_field text, name text,
  mimetype text);
INSERT INTO account_move VALUES (1, 'INV/2026/1', 'posted'), (2, 'INV/2026/2', 'posted'),
  (3, '/', 'draft');
INSERT INTO ir_attachment SELECT n, 'account.move', n, 'invoice_pdf_report_file', f,
  'application/pdf' FROM (VALUES (1, 'INV_2026_1.pdf'), (2, 'order.pdf'), (3, '_.pdf')) v (n, f);
""")
    psql(STEPS["invoice_pdf_17"].sql())
    assert psql("SELECT string_agg(id::text, ',') FROM ir_attachment WHERE res_field <> ''")[0] == (
        "1"
    )


def test_kvk_and_oin_move_and_nothing_entered_is_overwritten(psql):
    psql("""
CREATE TABLE res_country (id int, code text);
INSERT INTO res_country VALUES (1, 'NL');
CREATE TABLE res_partner (id int, country_id int, l10n_nl_kvk text, l10n_nl_oin text,
  company_registry text, peppol_eas text, peppol_endpoint text);
INSERT INTO res_partner VALUES (1, 1, '11112222', NULL, NULL, '0106', NULL),
  (2, 1, NULL, '00000001234567890000', '', '0106', NULL),
  (3, 1, '33334444', NULL, 'KEEP', '0106', 'mine'), (4, 1, NULL, NULL, NULL, '0106', NULL);
""")
    warned = psql(STEPS["nl_company_registry_17"].sql())[1]
    got = rows(
        psql,
        "SELECT company_registry r, peppol_eas e, peppol_endpoint p FROM res_partner ORDER BY id",
    )
    assert [(g["r"], g["e"], g["p"]) for g in got] == [
        ("11112222", "0106", "11112222"),
        ("00000001234567890000", "0190", "00000001234567890000"),
        ("KEEP", "0106", "mine"),
        (None, "0106", None),
    ]
    assert "ids 3" in warned


def test_private_contacts_of_nobody_are_named(psql):
    columns = "street, street2, city, zip, vat, function, phone, mobile, email, website, comment"
    typed = ", ".join(f"{c.strip()} text" for c in columns.split(","))
    psql(f"""
CREATE TABLE res_partner (id int);
INSERT INTO res_partner VALUES (1), (2), (3);
CREATE TABLE ou_res_partner_private (id int, {typed});
INSERT INTO ou_res_partner_private (id, street) VALUES (1, 'a'), (2, 'b'), (3, NULL);
CREATE TABLE hr_employee (address_home_id int);
INSERT INTO hr_employee VALUES (1);
""")
    warned = psql(STEPS["private_contacts_17"].sql())[1]
    assert warned.splitlines()[0].endswith("ids 2")
