"""deviations/tax_tags_19.sql against a real PostgreSQL, on the few columns it reads.

OOM_DOCKER=1 pytest tests/integration/test_tax_tags_sql.py   (about ten seconds)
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
STEP = deviations.for_hop("18.0 to 19.0")[0].sql()

SCHEMA = """
CREATE TABLE res_country (id int PRIMARY KEY, code text);
CREATE TABLE account_report (id int PRIMARY KEY, country_id int);
CREATE TABLE account_report_line (id int PRIMARY KEY, report_id int);
CREATE TABLE account_report_expression (report_line_id int, engine text, formula text);
CREATE TABLE account_account_tag (id serial PRIMARY KEY, name jsonb, applicability text,
  country_id int, active bool, color int, tax_negate bool, create_date timestamp,
  write_date timestamp);
CREATE TABLE account_move_line (id int PRIMARY KEY, move_id int, tax_line_id int, company_id int,
  date date, parent_state text, balance numeric, tax_tag_invert bool);
CREATE TABLE account_account_tag_account_move_line_rel (account_move_line_id int,
  account_account_tag_id int, PRIMARY KEY (account_move_line_id, account_account_tag_id));
CREATE TABLE account_tax (id int PRIMARY KEY, type_tax_use text, active bool);
CREATE TABLE account_tax_filiation_rel (parent_tax int, child_tax int);
CREATE TABLE account_tax_repartition_line (id int PRIMARY KEY, tax_id int, document_type text,
  repartition_type text, factor_percent numeric);
CREATE TABLE account_account_tag_account_tax_repartition_line_rel (
  account_tax_repartition_line_id int, account_account_tag_id int,
  PRIMARY KEY (account_tax_repartition_line_id, account_account_tag_id));
INSERT INTO res_country VALUES (1, 'NL'), (2, 'DE');
INSERT INTO account_report VALUES (1, 1), (2, 2);
INSERT INTO account_report_line VALUES (1, 1), (2, 2);
INSERT INTO account_report_expression VALUES
  (1, 'tax_tags', '-1a'), (1, 'tax_tags', '-2a'), (1, 'tax_tags', '5b'), (2, 'tax_tags', '66');
INSERT INTO account_account_tag (id, name, applicability, country_id, active, tax_negate)
SELECT n, jsonb_build_object('en_US', t), 'taxes', c, true, t LIKE '-%' FROM (VALUES
  (1, '+1a', 1), (2, '-1a', 1), (3, '+2a', 1), (4, '-2a', 1), (5, '+5b', 1), (6, '-5b', 1),
  (7, '+66', 2), (8, '-66', 2), (11, '1a', 1), (12, '2a', 1), (13, '5b', 1), (14, '66', 2)
) v (n, t, c);
SELECT setval('account_account_tag_id_seq', 100);
INSERT INTO account_tax VALUES (1, 'sale', true), (2, 'purchase', true), (3, 'purchase', true);
"""
# A sale and its credit note, and a purchase with VAT reverse charged.
GOOD = """
INSERT INTO account_move_line VALUES
  (1, 1, 1, 1, '2026-01-05', 'posted', -210, true), (2, 2, 1, 1, '2026-01-06', 'posted', 21, false),
  (3, 3, 2, 1, '2026-01-07', 'posted', 42, false), (4, 3, 2, 1, '2026-01-07', 'posted', -42, false);
INSERT INTO account_account_tag_account_move_line_rel VALUES (1, 1), (2, 2), (3, 3), (4, 6);
INSERT INTO account_tax_repartition_line VALUES
  (1, 1, 'invoice', 'tax', 100), (2, 1, 'refund', 'tax', 100),
  (3, 2, 'invoice', 'tax', 100), (4, 2, 'invoice', 'tax', -100);
INSERT INTO account_account_tag_account_tax_repartition_line_rel VALUES (1, 1), (2, 2), (3, 3),
  (4, 6);
"""
LINKS = (
    "SELECT json_object_agg(r.account_move_line_id, t.name->>'en_US') "
    "FROM account_account_tag_account_move_line_rel r "
    "JOIN account_account_tag t ON t.id = r.account_account_tag_id"
)
TAXES = LINKS.replace("account_move_line", "account_tax_repartition_line")


@pytest.fixture(scope="module")
def server():
    name = f"oom-taxtags-{uuid.uuid4().hex[:8]}"
    image = "mirror.gcr.io/library/postgres:16.16"
    run = ["docker", "run", "-d", "--rm", "--name", name, "--network", "none"]
    subprocess.run([*run, "-e", "POSTGRES_HOST_AUTH_METHOD=trust", image], check=True)
    try:
        for _ in range(60):  # -h: the image's first start listens on the socket only
            ready = ["docker", "exec", name, "pg_isready", "-q", "-h", "127.0.0.1"]
            if subprocess.run(ready).returncode == 0:
                break
            time.sleep(0.5)
        yield name
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def sql(server):
    db = f"t{uuid.uuid4().hex[:8]}"

    def run(text, to=db):
        psql = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", to]
        return subprocess.run(
            ["docker", "exec", server, *psql, "--single-transaction", "-c", text],
            capture_output=True,
            text=True,
        )

    subprocess.run(["docker", "exec", server, "createdb", "-U", "postgres", db], check=True)
    return run


def value(sql, text):
    proc = sql(text)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout or "null")


def load(sql, *parts):
    for part in (SCHEMA, *parts):
        proc = sql(part)
        assert proc.returncode == 0, proc.stderr


def test_items_and_taxes_move_and_the_dutch_reverse_charge_swaps(sql):
    load(sql, GOOD)
    proc = sql(STEP)
    assert proc.returncode == 0, proc.stderr
    assert "every box as before" in proc.stderr and "WARNING" not in proc.stderr
    assert value(sql, LINKS) == {"1": "1a", "2": "1a", "3": "5b", "4": "2a"}
    assert value(sql, TAXES) == {"1": "1a", "2": "1a", "3": "5b", "4": "2a"}
    assert value(sql, "SELECT count(*) FROM account_account_tag WHERE active AND id < 9") == 0
    again = sql(STEP)  # nothing left to move, nothing changes
    assert again.returncode == 0, again.stderr
    assert value(sql, LINKS) == {"1": "1a", "2": "1a", "3": "5b", "4": "2a"}


def test_an_amount_that_would_change_stops_and_keeps_nothing(sql):
    # A manual entry: the tag "+1a" on a line 18.0 counted without turning its sign.
    manual = """INSERT INTO account_move_line VALUES
      (9, 9, NULL, 1, '2026-02-01', 'posted', 50, false);
      INSERT INTO account_account_tag_account_move_line_rel VALUES (9, 1);"""
    load(sql, GOOD, manual)
    before = value(sql, LINKS)
    proc = sql(STEP)
    assert proc.returncode != 0
    assert "tax_tags_19: the VAT return would change" in proc.stderr
    assert "1 differ, first: NL 1a, company 1, 2026-02" in proc.stderr
    assert value(sql, LINKS) == before
    # The recipe's way out: a person accepts how 19.0 counts this one entry.
    load_fix = sql("UPDATE account_move_line SET tax_tag_invert = true WHERE id = 9")
    assert load_fix.returncode == 0
    # 18.0 then counts it as -50, as 19.0 does.
    assert sql(STEP).returncode == 0


GERMAN_TAX = """INSERT INTO account_tax_repartition_line VALUES
  (7, 3, 'invoice', 'tax', 100), (8, 3, 'invoice', 'tax', -100);
  INSERT INTO account_account_tag_account_tax_repartition_line_rel VALUES (7, 8);"""


def test_elsewhere_nothing_is_swapped_and_an_unused_tax_is_named(sql):
    load(sql, GOOD, GERMAN_TAX)
    proc = sql(STEP)
    assert proc.returncode == 0, proc.stderr
    assert "WARNING:  tax_tags_19: check these taxes by hand" in proc.stderr
    assert "1 taxes, ids 3" in proc.stderr
    assert value(sql, TAXES)["7"] == "66"


def test_elsewhere_a_box_19_redefined_stops(sql):
    used = """INSERT INTO account_move_line VALUES
      (7, 7, 3, 1, '2026-01-07', 'posted', 19, false),
      (8, 7, 3, 1, '2026-01-07', 'posted', -19, false);
      INSERT INTO account_account_tag_account_move_line_rel VALUES (7, 8);"""
    load(sql, GERMAN_TAX, used)
    proc = sql(STEP)
    assert proc.returncode != 0 and "DE 66, company 1, 2026-01" in proc.stderr


def test_a_report_of_the_customers_own_gets_its_tag(sql):
    own = """INSERT INTO account_report_expression VALUES (1, 'tax_tags', 'Own box');
      INSERT INTO account_account_tag (id, name, applicability, country_id, active, tax_negate)
      VALUES (30, '{"en_US": "+Own box", "nl_NL": "+Eigen vak"}', 'taxes', 1, true, false);
      INSERT INTO account_move_line VALUES (9, 9, NULL, 1, '2026-02-01', 'posted', 50, false);
      INSERT INTO account_account_tag_account_move_line_rel VALUES (9, 30);"""
    load(sql, own)
    proc = sql(STEP)
    assert proc.returncode == 0, proc.stderr
    assert value(sql, LINKS) == {"9": "Own box"}
    name = "SELECT name->>'nl_NL' = 'Eigen vak' FROM account_account_tag WHERE id > 100"
    assert value(sql, f"SELECT to_json(x) FROM ({name}) y(x)") is True


def test_a_database_without_accounting_is_left_alone(sql):
    proc = sql(STEP)
    assert proc.returncode == 0, proc.stderr
