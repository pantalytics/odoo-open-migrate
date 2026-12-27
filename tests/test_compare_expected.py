"""Check 1 after the open apps took over: "expected" only when it adds up, record by record.

Two small SQLite databases stand in for `ref` and `work`: a backup with one asset model, two
assets, three entries (two of them drafts with two items each), and what became of them.
"""

import sqlite3

import pytest

from odoo_open_migrate.compare import Compare

BOOKS = """
CREATE TABLE ir_module_module (id int, name text, state text);
CREATE TABLE ir_module_module_dependency (name text, module_id int);
CREATE TABLE ir_model (id int, model text, transient int);
CREATE TABLE ir_model_data (module text, model text, res_id int);
CREATE TABLE account_asset (id int);
CREATE TABLE account_move (id int);
CREATE TABLE account_move_line (id int, move_id int);
CREATE TABLE ir_rule (id int);
CREATE TABLE account_tax (id int);
CREATE TABLE account_tax_repartition_line (id int, tax_id int);
CREATE TABLE ir_cron_progress (id int);
INSERT INTO ir_module_module VALUES (1, 'base', 'installed'), (2, 'account_asset', 'installed');
INSERT INTO ir_model (id, model) VALUES (1, 'account.asset'), (2, 'account.move'),
  (3, 'account.move.line'), (4, 'ir.rule'),
  (5, 'account.tax'), (6, 'account.tax.repartition.line'), (7, 'ir.cron.progress');
INSERT INTO account_tax VALUES (1);
INSERT INTO account_tax_repartition_line VALUES (1, 1), (2, 1);
INSERT INTO ir_model_data VALUES ('base', 'account.tax', 1);
INSERT INTO ir_rule VALUES (1);
"""
REF = """
INSERT INTO account_asset VALUES (1), (2), (3);
INSERT INTO account_move VALUES (10), (11), (12);
INSERT INTO account_move_line VALUES (100, 10), (110, 11), (111, 11), (120, 12), (121, 12);
"""
WORK = """
CREATE TABLE account_asset_line (id int);
CREATE TABLE account_asset_profile (id int);
INSERT INTO account_asset VALUES (1), (2);
INSERT INTO account_move VALUES (10);
INSERT INTO account_move_line VALUES (100, 10);
INSERT INTO account_asset_line VALUES (50), (51);
INSERT INTO account_asset_profile VALUES (7);
INSERT INTO ir_rule VALUES (2);
"""


class Xor:
    """PostgreSQL's bit_xor."""

    def __init__(self):
        self.value = 0

    def step(self, value):
        self.value ^= value

    def finalize(self):
        return self.value


class Runner:
    def __init__(self):
        self.dbs = {}
        for name, rows in (("ref", REF), ("work", WORK)):
            self.dbs[name] = db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.executescript(BOOKS + rows)
            db.create_function("hashtextextended", 2, lambda text, seed: hash((text, seed)))
            db.create_aggregate("bit_xor", 1, Xor)
        self.became = {}
        self.said = {
            "moved": {
                "account.asset": [
                    [1, "account.asset.profile", 7],
                    [2, "account.asset", 1],
                    [3, "account.asset", 2],
                ],
                "account.move": [[11, "account.asset.line", 50], [12, "account.asset.line", 51]],
            },
            "made": {"ir.rule": [["access of portal users in an open app", [2]]]},
        }

    def query(self, job_dir, db, sql, limit=0, timeout_ms=0):
        if "pg_class" in sql:
            sql = "SELECT name AS t, 1 AS r FROM sqlite_master WHERE type = 'table'"
        elif "information_schema" in sql:
            return []
        return [dict(r) for r in self.dbs[db].execute(sql)]

    def settled(self, job_dir):
        return {"expected": self.said, "became": self.became}


@pytest.fixture
def runner():
    return Runner()


def records(runner, tmp_path):
    return Compare(runner, tmp_path, ["account_asset"]).records()


def test_what_the_open_apps_made_of_it_is_expected_with_the_reason_and_the_count(runner, tmp_path):
    result = records(runner, tmp_path)
    assert result["ok"] is True, result["detail"]
    said = result["detail"].split("; expected: ")[1]
    assert "account.asset 3 to 2 (1 became account.asset.profile)" in said
    assert "account.move 3 to 1 (2 became account.asset.line)" in said
    assert "account.move.line 5 to 1 (4 of 2 account.move that became something else)" in said
    assert "ir.rule 1 to 2 (1 made for access of portal users in an open app)" in said


BROKEN = {
    "an entry more is gone": ("ref", "INSERT INTO account_move VALUES (13)", "account.move 4"),
    "a line it became is not there": (
        "work",
        "DELETE FROM account_asset_line WHERE id = 51",
        "account.move 3",
    ),
    "an item of an entry that stayed is gone": (
        "ref",
        "INSERT INTO account_move_line VALUES (101, 10)",
        "account.move.line 6",
    ),
    "an asset nobody named is gone": (
        "ref",
        "INSERT INTO account_asset VALUES (4)",
        "account.asset 4",
    ),
    "a profile is not there": ("work", "DELETE FROM account_asset_profile", "account.asset 3"),
    "a rule nobody named came": ("work", "INSERT INTO ir_rule VALUES (3)", "ir.rule 1 to 3"),
}


@pytest.mark.parametrize("why", BROKEN)
def test_anything_that_does_not_add_up_still_differs(runner, tmp_path, why):
    db, sql, said = BROKEN[why]
    runner.dbs[db].execute(sql)
    result = records(runner, tmp_path)
    assert result["ok"] is False
    differs = result["detail"].split("differ: ")[1].split("; expected")[0]
    assert said in differs


def test_two_entries_that_became_one_line_do_not_add_up(runner, tmp_path):
    runner.said["moved"]["account.move"][1][2] = 50
    assert "account.move 3 to 1" in records(runner, tmp_path)["detail"].split("; expected")[0]


def test_without_enterprise_nothing_is_expected(runner, tmp_path):
    result = Compare(runner, tmp_path).records()
    assert result["ok"] is False and "expected" not in result["detail"]


def test_records_that_only_got_other_ids_are_the_same_when_every_one_is_there(runner, tmp_path):
    """An open app with a model of the same name and records of its own (`helpdesk.ticket`)."""
    for db, ids in (("ref", "(1), (2), (3)"), ("work", "(11), (12), (13)")):
        runner.dbs[db].execute("DELETE FROM account_asset")
        runner.dbs[db].execute(f"INSERT INTO account_asset VALUES {ids}")
    del runner.said["moved"]["account.asset"]
    runner.became = {"account.asset": [[1, "account.asset", 11, 3]]}
    assert "with ids of the open app's own" in records(runner, tmp_path)["detail"]
    runner.dbs["work"].execute("DELETE FROM account_asset WHERE id = 12")
    assert "account.asset 3 to 2" in records(runner, tmp_path)["detail"].split("; expected")[0]


PLANNED = "entries of a loan that the open app planned again"


@pytest.fixture
def planned(runner):
    """Entry 13 was a draft with two items. Now 20 and 21 do the same, with items of their own."""
    for db in runner.dbs.values():
        db.execute("ALTER TABLE account_move ADD COLUMN state text DEFAULT 'posted'")
    runner.dbs["ref"].executescript(
        "INSERT INTO account_move VALUES (13, 'draft');"
        "INSERT INTO account_move_line VALUES (130, 13), (131, 13);"
    )
    runner.dbs["work"].executescript(
        "INSERT INTO account_move VALUES (20, 'draft'), (21, 'draft');"
        "INSERT INTO account_move_line VALUES (200, 20), (201, 20), (210, 21), (211, 21);"
    )
    runner.said["replaced"] = {"account.move": [[PLANNED, [13]]]}
    runner.said["made"]["account.move"] = [["the entries of a loan still to come", [20, 21]]]
    return runner


def test_a_draft_that_was_planned_again_is_expected_with_its_items(planned, tmp_path):
    result = records(planned, tmp_path)
    assert result["ok"] is True, result["detail"]
    assert f"1 {PLANNED}" in result["detail"]
    assert "2 made for the entries of a loan still to come" in result["detail"]


@pytest.mark.parametrize(
    ("db", "sql"),
    [
        ("ref", "UPDATE account_move SET state = 'posted' WHERE id = 13"),
        ("ref", "INSERT INTO account_move VALUES (14, 'draft')"),
        ("ref", "INSERT INTO account_move_line VALUES (102, 10)"),
        ("work", "INSERT INTO account_move VALUES (22, 'draft')"),
        ("work", "INSERT INTO account_move_line VALUES (102, 10)"),
    ],
    ids=["it was posted", "another draft went", "a posted item went", "one more", "an item more"],
)
def test_nothing_else_goes_or_comes_with_them(planned, tmp_path, db, sql):
    planned.dbs[db].execute(sql)
    result = records(planned, tmp_path)
    assert result["ok"] is False, result["detail"]
    assert "account.move" in result["detail"].split("differ: ")[1].split("; expected")[0]


NEW_TAX = """
INSERT INTO account_tax VALUES (2);
INSERT INTO ir_model_data VALUES ('base', 'account.tax', 2);
INSERT INTO account_tax_repartition_line VALUES (3, 2), (4, 2);
"""


def test_a_tax_that_an_open_app_brings_brings_its_lines(runner, tmp_path):
    runner.dbs["work"].executescript(NEW_TAX)
    result = records(runner, tmp_path)
    assert result["ok"] is True, result["detail"]
    words = "account.tax.repartition.line 2 to 4 (2 of 1 account.tax that an open app brought)"
    assert words in result["detail"].split("; expected: ")[1]


def test_a_new_line_on_a_tax_that_was_there_differs(runner, tmp_path):
    runner.dbs["work"].executescript(NEW_TAX)
    runner.dbs["work"].execute("INSERT INTO account_tax_repartition_line VALUES (5, 1)")
    result = records(runner, tmp_path)
    assert result["ok"] is False and "account.tax.repartition.line 2 to 5" in result["detail"]


def test_how_far_a_scheduled_action_was_is_no_record_of_the_customer(runner, tmp_path):
    runner.dbs["ref"].execute("INSERT INTO ir_cron_progress VALUES (1)")
    assert records(runner, tmp_path)["ok"] is True
