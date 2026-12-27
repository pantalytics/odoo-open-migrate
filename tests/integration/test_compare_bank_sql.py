"""Check 13 on a message that quoted a key to a bank: only the key may be gone.

OOM_DOCKER=1 pytest tests/integration/test_compare_bank_sql.py   (about ten seconds)
"""

import json
import os
import re
from types import SimpleNamespace

import pytest

from odoo_open_migrate.compare_opened import CONNECTION, keys_taken_out
from odoo_open_migrate.runner.community import strip_sql
from odoo_open_migrate.runner.readonly import check

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("OOM_DOCKER") != "1", reason="needs OOM_DOCKER=1"),
]
BEFORE = """
CREATE SCHEMA ref; SET search_path = ref;
CREATE TABLE account_online_link (id int, name text, client_id varchar, access_token varchar);
INSERT INTO account_online_link VALUES (1, 'Demo Bank', 'key-client-1', 'key-access-1');
CREATE TABLE mail_message (id int, model text, body text, subject text);
INSERT INTO mail_message VALUES (1, 'account.journal', 'No key-client-1, no key-access-1', NULL),
  (2, 'account.journal', 'Demo Bank is there', NULL), (3, 'res.partner', 'key-client-1', NULL);
CREATE SCHEMA work; SET search_path = work;
CREATE TABLE mail_message AS SELECT * FROM ref.mail_message;
UPDATE mail_message SET body = 'No ***, no ***' WHERE id = 1;
"""
# The types by the names the comparer reads (compare_types.py).
TYPES = """SELECT c.relname AS t, a.attname AS c, y.typname AS y FROM pg_class c
JOIN pg_namespace s ON s.oid = c.relnamespace AND s.nspname = 'ref'
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 JOIN pg_type y ON y.oid = a.atttypid
WHERE c.relkind = 'r'"""


def look(sql, damage=""):
    proc = sql(BEFORE + damage)
    assert proc.returncode == 0, proc.stderr

    def q(db, query):
        check(query)
        said = sql(f"SET search_path = {db}; SELECT coalesce(json_agg(r), '[]') FROM ({query}) r")
        assert said.returncode == 0, said.stderr
        return json.loads(said.stdout)

    columns = {}
    for r in q("ref", TYPES):
        columns.setdefault(r["t"], {})[r["c"]] = r["y"]
    return keys_taken_out(SimpleNamespace(q=q, both=lambda *_names: True), columns)


def test_a_message_with_its_keys_taken_out_is_named(sql):
    assert look(sql) == {("mail_message", "body"): {1}}


@pytest.mark.parametrize("body", ["No ***, no key-access-1", "No ***", "***", ""])
def test_a_message_that_lost_anything_else_is_a_difference(sql, body):
    said = look(sql, f"UPDATE work.mail_message SET body = '{body}' WHERE id = 1;")
    assert said == {("mail_message", "body"): set()}


def test_the_list_is_the_one_that_strip_sql_goes_by():
    text = strip_sql(["account_online_synchronization"])
    body = text.split("of_a_connection(c text)")[1].split("$$")[1]
    assert set(re.findall(r"'(\w+)'", body)) == set(CONNECTION)
