"""screens/modern.py: the customer's own views in the words of the new version."""

import ast
import re
from pathlib import Path

import pytest

from odoo_open_migrate import screens

etree = pytest.importorskip("lxml.etree")


@pytest.fixture(scope="module")
def ns():
    ns = {"ast": ast, "re": re, "etree": etree}
    exec((Path(screens.__file__).parent / "modern.py").read_text(), ns)
    return ns


def write(ns, text):
    root = etree.fromstring(text)
    changed = ns["modern"](root)
    return changed, etree.tostring(root, encoding="unicode")


@pytest.mark.parametrize(
    ("domain", "wanted"),
    [
        ("[('a', '=', False)]", "not a"),
        ("[('a', '!=', False)]", "a"),
        ("[('a', '=', True)]", "a"),
        ("[('a', '=', 0)]", "a == 0"),
        ("[('a', '=', 1)]", "a == 1"),
        ("[('state', '!=', 'draft')]", "state != 'draft'"),
        ("[('state', 'not in', ['draft', 'sent'])]", "state not in ['draft', 'sent']"),
        ("[('a', '=', False), ('b', '=', 1)]", "not a and b == 1"),
        ("['|', ('a', '=', False), ('b', '=', 1)]", "(not a or b == 1)"),
        ("['|', ('a', '=', 1), '&', ('b', '=', 2), ('c', '=', 3)]", "(a == 1 or (b == 2 and c == 3))"),  # noqa: E501
        ("['!', ('a', '=', 1)]", "not (a == 1)"),
        ("[('user_id', '!=', uid)]", "user_id != uid"),
        ("[(1, '=', 1)]", "1 == 1"),
        ("[]", "True"),
        ("True", "True"),
    ],
)  # fmt: skip
def test_a_domain_becomes_an_expression(ns, domain, wanted):
    assert ns["conditions"](f"{{'invisible': {domain}}}") == {"invisible": wanted}


def test_tree_becomes_list_everywhere(ns):
    text = '<form><field name="line_ids"><tree><field name="a"/></tree></field></form>'
    assert write(ns, text) == (True, text.replace("tree>", "list>"))
    changed, new = write(ns, "<xpath expr=\"//tree/field[@name='tree_id']\"/>")
    assert changed and "//list/field[@name='tree_id']" in new


def test_attrs_and_states_become_attributes(ns):
    text = (
        "<form><field name=\"a\" readonly=\"1\" attrs=\"{'invisible': [('b', '=', False)], "
        "'readonly': [('c', '=', 2)]}\"/><button name=\"go\" states=\"draft,sent\"/></form>"
    )
    changed, new = write(ns, text)
    fields = etree.fromstring(new)
    assert changed and dict(fields[0].attrib) == {
        "name": "a",
        "readonly": "1",
        "invisible": "not b",
    }
    assert dict(fields[1].attrib) == {
        "name": "go", "invisible": "state not in ['draft', 'sent']"
    }  # fmt: skip


def test_two_conditions_on_one_attribute_are_joined(ns):
    text = "<field name='a' invisible='x' attrs=\"{'invisible': [('b', '=', 1)]}\"/>"
    assert etree.fromstring(write(ns, text)[1]).get("invisible") == "(x) or (b == 1)"


def test_an_extension_that_sets_attrs(ns):
    text = (
        '<xpath expr="//field[@name=\'a\']" position="attributes"><attribute name="attrs">'
        "{'required': [('b', '=', 1)]}</attribute></xpath>"
    )
    new = etree.fromstring(write(ns, text)[1])
    assert [(n.get("name"), n.text) for n in new] == [("required", "b == 1")]


@pytest.mark.parametrize(
    "attrs",
    ["{'invisible': [('a', 'child_of', 1)]}", "{'invisible': ['|', ('a', '=', 1)]}", "nonsense("],
)
def test_what_it_does_not_know_stays(ns, attrs):
    text = f'<field name="a" attrs="{attrs}"/>'
    assert write(ns, text) == (False, text)
