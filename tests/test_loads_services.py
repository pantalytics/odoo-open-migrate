"""Rules of the load scripts for appointments, timesheets and worksheets, without Docker. The same
on a real Odoo: tests/fixtures/kept/ (scripts/try_load.py) and check_services.py."""

import ast
from collections import Counter
from types import SimpleNamespace

import pytest
from lxml import etree
from test_kept import HERE
from test_kept_links import function


def text(value):
    return value.get("en_US") if isinstance(value, dict) else value


KEPT = SimpleNamespace(text=text)


def constant(script, name):
    tree = ast.parse((HERE / "loads" / f"{script}.py").read_text())
    return next(
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and n.targets[0].id == name
    )


# -- worksheets ----------------------------------------------------------------------------------


def field(name, ttype="char", label=None, **more):
    return {
        "name": name, "ttype": ttype, "label": {"en_US": label or name}, "help": None,
        "relation": None, "required": False, "stored": True, "options": None, **more,
    }  # fmt: skip


def asked(arch, *fields):
    count, names = Counter(), {"kept": KEPT, "KINDS": constant("worksheets", "KINDS")}
    names |= {"TASK": "project.task", "QUALITY": constant("worksheets", "QUALITY"), "count": count}
    for name in ("kind_of", "is_link", "in_order"):
        names[name] = function("worksheets", name, **names)
    # the functions call each other by name: give each the whole set
    names["form_of"] = lambda _model: arch if arch is None else etree.fromstring(arch)
    names["ASKED"] = {"x_sheet": list(fields)}
    questions = function("worksheets", "questions_of", **names)("x_sheet")
    return [q if isinstance(q, str) else (q["name"], q["kind"], q["shown"]) for q in questions], (
        count
    )


def test_questions_are_in_the_order_of_the_form_under_its_headings():
    out, _count = asked(
        '<form><group string="Before"><field name="b"/></group><group string="Empty"/>'
        '<group string="After"><field name="a"/></group></form>',
        field("a"),
        field("b"),
    )
    assert out == ["Before", ("b", "text", True), "After", ("a", "text", True)]


def test_what_no_form_shows_comes_last_and_is_no_question_of_the_template():
    arch = '<form><field name="a"/><group invisible="1"><field name="b"/></group></form>'
    out, _count = asked(arch, field("b"), field("a"))
    assert out == [("a", "text", True), ("b", "text", False)]
    out, _count = asked(None, field("b"))  # no form at all: every field is a question
    assert out == [("b", "text", True)]


def test_the_link_to_the_job_a_name_of_a_file_and_a_borrowed_value_are_no_questions():
    out, count = asked(
        '<form><field name="x_job"/><field name="pdf" filename="pdf_name"/><field name="far"/>'
        "</form>",
        field("x_name"),
        field("x_job", "many2one", relation="project.task"),
        field("pdf", "binary"),
        field("pdf_name"),
        field("far", stored=False),
    )
    assert out == [("pdf", "file", True)] and count["looked"] == 1


@pytest.mark.parametrize(
    ("ttype", "widget", "options", "kind"),
    [
        ("binary", "signature", None, "signature"),
        ("binary", "image", None, "photo"),
        ("binary", None, None, "file"),
        ("selection", None, [["a", "A"]], "choice"),
        ("selection", None, None, "text"),  # nothing to choose from is known
        ("monetary", None, None, "number"),
        ("html", None, None, "long_text"),
        ("json", None, None, "long_text"),  # a kind nobody thought of stays readable
    ],
)
def test_each_kind_of_field_has_its_question(ttype, widget, options, kind):
    kind_of = function("worksheets", "kind_of", KINDS=constant("worksheets", "KINDS"))
    assert kind_of(field("a", ttype, options=options), widget) == kind


def test_two_choices_with_one_name_can_be_told_apart():
    options_of = function("worksheets", "options_of", kept=KEPT)
    options = [["a", {"en_US": "Bad"}], ["b", {"en_US": "Bad"}], ["c", None]]
    assert options_of({"options": options}) == {"a": "Bad", "b": "Bad (b)", "c": "c"}


# -- appointments --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "active", "state", "said"),
    [
        ("booked", True, "booked", {}),
        ("attended", False, "attended", {}),  # history stays what it was
        ("booked", False, "cancelled", {"archived": 1}),  # nobody is reminded of it
        ("request", False, "cancelled", {"archived": 1}),
        (None, True, "booked", {"status": 1}),
        (None, False, "cancelled", {"status": 1}),
    ],
)
def test_how_a_booking_stands(status, active, state, said):
    count = Counter()
    states = ("request", "booked", "attended", "no_show", "cancelled")
    state_of = function("appointment_bookings", "state_of", STATES=states, count=count)
    assert state_of({"appointment_status": status}, {"active": active}) == state
    assert dict(count) == said


# -- timesheets ----------------------------------------------------------------------------------


def test_a_setting_that_cannot_be_here_gets_the_nearest_and_is_counted():
    count = Counter()
    nearest = function("timesheets", "nearest", count=count)
    assert [nearest(n, 1, 28) for n in (0, 5, 40)] == [1, 5, 28]
    assert count["number"] == 2
