"""How a column nobody has read is recognised (`loads/shape.py`): exactly one fits, or none."""

from types import SimpleNamespace

import pytest

from odoo_open_migrate.community import plan

FIELDS = [
    ("c_a", "date", None, "Appraisal Date"),
    ("c_b", "html", None, "Notes"),
    ("c_c", "html", None, "notes "),
    ("c_d", "many2one", "hr.employee", "Employee"),
    ("c_gone", "date", None, "Deadline"),
]


@pytest.fixture
def space():
    said = []
    cr = SimpleNamespace(execute=lambda *_a: None, fetchall=lambda: FIELDS)
    kept = SimpleNamespace(
        cr=cr, SCHEMA="s", note=said.append, columns=lambda _t: {"c_a", "c_b", "c_c", "c_d"}
    )
    names = {"kept": kept}
    exec((plan.HERE / "loads" / "shape.py").read_text(), names)
    return SimpleNamespace(
        shape=names["Shape"]("x_talk", "Talks"), one_of=names["one_of"], said=said
    )


def test_a_column_counts_only_when_one_fits(space):
    assert space.shape.column("date", "appraisal date") == "c_a"
    assert space.shape.column("many2one", relation="hr.employee") == "c_d"
    assert space.shape.column("char", "Appraisal Date") is None, "another type"
    assert space.shape.column("html", "Notes") is None, "two fit: which one is a guess"
    assert space.shape.column("date", "Deadline") is None, "a field without a column"


def test_what_is_not_recognised_is_named(space):
    found = space.shape.ask(
        day=("date", ("Appraisal Date",), None), note=("html", ("Notes",), None)
    )
    assert found == {"day": "c_a", "note": None}
    assert len(space.said) == 1 and "Notes" in space.said[0]


def test_a_word_we_do_not_know_has_no_value(space):
    words = {"done": ("done", "all done")}
    assert space.one_of("All_done", words) == "done"
    assert space.one_of("3_done", words) == "done", "a number that keeps them in order"
    assert space.one_of("finished", words) is None and space.one_of(None, words) is None
