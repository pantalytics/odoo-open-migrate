"""screens/paths.py: which names in code, domains and templates do not exist. It runs inside
Odoo, so a small stand-in for `env` gives it the models."""

import ast
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from odoo_open_migrate import screens
from odoo_open_migrate.runner.screens import script

MODELS = {
    "res.partner": {"name": None, "phone": None, "country_id": "res.country", "date": None},
    "res.country": {"code": None},
    "sale.order": {"partner_id": "res.partner", "date_order": None},
}


class Env(dict):
    cr = None


def model(fields):
    made = {
        name: SimpleNamespace(
            comodel_name=to, relational=bool(to), type="datetime" if "date" in name else "char"
        )
        for name, to in fields.items()
    }
    methods = dict.fromkeys(("write", "search", "mapped", "filtered"))
    return type("Model", (), {"_fields": made, **methods})()


@pytest.fixture
def names():
    ns = {"env": Env({name: model(fields) for name, fields in MODELS.items()})}
    exec((Path(screens.__file__).parent / "paths.py").read_text(), ns)
    return ns


def said(missing):
    return [f"{m['model']}.{m['field']}" for m in missing]


@pytest.mark.parametrize(
    "code, missing",
    [
        ("record.phone", []),
        ("record.mobile", ["res.partner.mobile"]),
        ("for r in records:\n    r.write({'mobile': r.phone})", ["res.partner.mobile"]),
        ("env['res.partner'].search([('mobile', '=', 1)])", ["res.partner.mobile"]),
        ("env['sale.order'].search([]).partner_id.mobile", ["res.partner.mobile"]),
        ("env['crm.gone'].search([])", ["crm.gone.None"]),
        ("records.mapped('country_id.name')", ["res.country.name"]),
        ("records.filtered(lambda p: p.country_id.gone)", ["res.country.gone"]),
        ("x = {}\nx.mobile", []),  # nothing known about it: nothing said
        ("record.write({'phone': 1})\nrecord.country_id.code", []),
        ("this is not python", []),
    ],
)
def test_code(names, code, missing):
    roots = {"record": "res.partner", "records": "res.partner"}
    assert said(names["in_code"](code, roots) or []) == missing


@pytest.mark.parametrize(
    "domain, missing",
    [
        ("[('country_id.code', '=', 'NL'), '|', ('phone', '=', x), ('id', 'in', [1])]", []),
        ("['&', ('mobile', '!=', False), ('phone', '=', 1)]", ["res.partner.mobile"]),
        ("[('country_id', 'any', [('gone', '=', 1)])]", ["res.country.gone"]),
        ("[('date.month_number', '=', 3)]", []),
        ("", []),
        (None, []),
    ],
)
def test_domains(names, domain, missing):
    assert said(names["in_domain"](domain, "res.partner")) == missing


def test_a_saved_filter_groups_by_a_field_that_went(names):
    context = "{'group_by': ['date:month', 'mobile'], 'graph_measure': '__count'}"
    assert said(names["in_context"](context, "res.partner")) == ["res.partner.mobile"]


def test_a_template(names):
    root = ElementTree.fromstring(
        "<div><p t-foreach='object.partner_id' t-as='p'><t t-out='p.mobile'/></p>"
        "<a t-attf-href='/x/{{ object.date_order }}'/><t t-set='p' t-value='1'/>"
        "<t t-if='p.gone'/></div>"
    )
    assert said(names["in_template"](root, {"object": "sale.order"})) == ["res.partner.mobile"]
    line = "Hello {{ object.partner_id.mobile }} of {{ object.date_order }}"
    assert said(names["in_text"](line, {"object": "sale.order"})) == ["res.partner.mobile"]


def test_the_whole_script_is_python_and_carries_what_went():
    text = script({"res.partner": ["mobile"]})
    program = ast.literal_eval(ast.parse(text).body[0].value.args[0].args[0])
    compile(program, "parts", "exec")
    assert program.startswith("GONE = {'res.partner': ['mobile']}")
