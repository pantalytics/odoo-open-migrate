import json
from pathlib import Path

import pytest

from odoo_open_migrate import coverage
from odoo_open_migrate.coverage import (
    Row,
    load_hop,
    load_odoo,
    parse_moved,
    parse_renamed,
    parse_rst,
)

DATA = Path(coverage.__file__).parent / "data"

PAGE = """\
Module coverage 18.0 -> 19.0
============================

+----------------------+----------------+-----------------------------+
| Module               | Status         + Extra Information           |
+======================+================+=============================+
| account              |Done            |                             |
+----------------------+----------------+-----------------------------+
| account_fleet        |                |No DB layout changes.        |
+----------------------+----------------+-----------------------------+
| |del| account_sequence| Done          |Merged into account.         |
+----------------------+----------------+-----------------------------+
| |del| note           | Done           |Renamed to project_todo.     |
+----------------------+----------------+-----------------------------+
| |new| account_peppol |                |                             |
+----------------------+----------------+-----------------------------+
| crm                  |Nothing to do   |                             |
+----------------------+----------------+-----------------------------+
"""


def test_parse_rows():
    rows = parse_rst(PAGE)
    assert rows["account"].covered
    assert rows["crm"].covered
    assert not rows["account_fleet"].covered
    assert rows["account_fleet"].note == "No DB layout changes."
    assert rows["account_peppol"].new


def test_parse_moves():
    rows = parse_rst(PAGE)
    assert rows["account_sequence"].removed
    assert rows["account_sequence"].moved_to == "account"
    assert rows["note"].moved_to == "project_todo"
    assert rows["account"].moved_to is None


def test_parse_refuses_a_page_without_rows():
    with pytest.raises(ValueError):
        parse_rst("<html>not found</html>")


@pytest.mark.parametrize("source", [16, 17, 18])
def test_shipped_tables_load_with_their_source(source):
    hop = load_hop(source)
    assert hop.target == source + 1
    assert hop.source_url.startswith("https://raw.githubusercontent.com/OCA/OpenUpgrade/")
    assert len(hop.commit) == 40
    assert hop.rows["base"].covered
    assert hop.rows["account"].covered


def test_no_table_for_an_unsupported_hop():
    with pytest.raises(LookupError):
        load_hop(14)


def test_renames_to_a_module_that_is_not_odoos_are_kept():
    rows = {"a": Row("a", "Done", ""), "b": Row("b", "Done", "")}
    text = 'renamed_modules = {"a": "a_oca", "x": "x_oca", "old": "b"}\nmerged_modules = {"c": "d"}'
    assert parse_renamed(text, rows) == {"a": "a_oca", "x": "x_oca"}
    with pytest.raises(ValueError):
        parse_renamed("merged_modules = {}", rows)


def test_moves_of_odoos_modules_without_a_row_are_kept():
    rows = {"a": Row("a", "Done", ""), "b": Row("b", "Done", "")}
    text = 'renamed_modules = {"a": "b", "x": "b"}\nmerged_modules = {"y": "a", "oca": "a"}'
    assert parse_moved(text, rows, {"a", "b", "x", "y"}) == {"x": "b", "y": "a"}


@pytest.mark.parametrize("major", [16, 17, 18, 19])
def test_the_list_of_odoos_modules_says_where_it_is_from(major):
    raw = json.loads((DATA / f"odoo-{major}.0.json").read_text())
    assert raw["source_url"] == f"https://github.com/odoo/odoo/tree/{raw['commit']}"
    assert len(raw["commit"]) == 40 and raw["fetched"] and raw["branch"] == f"{major}.0"
    found = load_odoo(major)
    assert {"base", "web", "account", "test_lint"} <= found.modules
    assert not found.modules & found.removed
    assert "web_enterprise" not in found.ever


def test_no_list_for_another_version():
    with pytest.raises(LookupError):
        load_odoo(15)
