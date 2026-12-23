"""kept.py, the start of every load script: what it refuses, and which files it saves.

It runs inside `odoo shell`; here `env` is a small stand-in.
"""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import odoo_open_migrate.community as community
from odoo_open_migrate.community import plan

HERE = Path(community.__file__).parent


class Cursor:
    def __init__(self, rows=()):
        self.rows, self.said = list(rows), []

    def execute(self, sql, params=()):
        self.said.append(sql)

    def fetchall(self):
        return self.rows if "FROM dms_file" in self.said[-1] else []


class Env(dict):
    cr = None

    def flush_all(self):
        pass


def kept(cr=None, **models):
    env = Env({name.replace("__", "."): model for name, model in models.items()})
    env.cr = cr or Cursor()
    names = {"env": env}
    exec((HERE / "kept.py").read_text(), names)  # as the runner does
    return names["kept"]


class Files:
    """`dms.file` with our app on it, writing down what it is asked."""

    pan_url = None

    def __init__(self):
        self.adopted = []

    def browse(self, i):
        self.now = i
        return self

    def _pan_adopt_attachment(self, attachment, from_models=()):
        self.adopted.append((self.now, attachment, from_models))


def test_an_open_app_without_what_the_load_uses_is_a_named_stop():
    k = kept(dms__file=Files())
    k.needs("pan_documents", {"dms.file": "pan_url _pan_adopt_attachment"})
    with pytest.raises(RuntimeError, match=r"^open_app_does_not_fit: .*dms\.file\._pan_adopt_new,"):
        k.needs("pan_documents", {"dms.file": "_pan_adopt_new", "dms.tag": "pan_role"})


CORE = re.compile(  # Community's own models, as far as the load scripts use them
    r"(hr|ir|mail|product|project|rating|res|resource|sale|utm)\..*"
    r"|account\.(account|journal|move|move\.line|tax|fiscal\.position|analytic\.line)"
)
NOT_OURS = {"pan_changed", "pan_refused", "pan_saved"}  # values of a selection
MODULES = {f"pan_{n}" for n in ("accounting", "documents", "field_service", "helpdesk", "sign")}
MODULES |= {"pan_dashboards"}


@pytest.mark.parametrize("name", plan.LOADS)
def test_every_load_checks_the_open_app_before_anything_is_written(name):
    """What it uses of ours is named in needs.json, and looked at first."""
    text = (HERE / "loads" / f"{name}.py").read_text()
    needs = plan.needs()[name]
    script = plan.load_script(name)
    assert script.startswith(f"kept.needs({plan.LOADS[name]!r}, {{") and text in script
    ran = {}
    exec(script.split("\n")[0], {"kept": SimpleNamespace(needs=lambda *a: ran.update(a=a))})
    assert ran["a"] == (plan.LOADS[name], needs)
    models = set(re.findall(r'env\["([a-z_.]+)"\]', text))
    unknown = {m for m in models - set(needs) if not CORE.fullmatch(m)}
    assert not unknown
    module = re.escape(plan.LOADS[name].replace("_", "."))
    ours = set(re.findall(r"\b_?pan_\w+", re.sub(rf"\b(pan_documents\w*|{module}\S*)", "", text)))
    named = set(" ".join(needs.values()).split())
    assert not {n for n in ours if n.lstrip("_") not in MODULES} - named - NOT_OURS


def test_what_a_loaded_file_shows_is_saved_before_the_clean_up():
    files = Files()
    k = kept(Cursor([(7, 70, "oom:hr.payslip"), (8, 80, "oom:x")]), dms__file=files)
    k.adopt_files()
    assert files.adopted == [(7, 70, ("oom:hr.payslip",)), (8, 80, ("oom:x",))]
    kept().adopt_files()  # no Documents here: nothing to save

    settle = (HERE / "settle.py").read_text()
    assert settle.index("kept.adopt_files()") < settle.index("def export_files")
