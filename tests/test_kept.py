"""kept.py, the start of every load script: what it refuses, and which files it saves.

It runs inside `odoo shell`; here `env` is a small stand-in.
"""

import re
from pathlib import Path

import pytest

import odoo_open_migrate.community as community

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


def test_the_documents_load_names_everything_of_ours_it_uses():
    text = (HERE / "loads" / "documents.py").read_text()
    _head, block, rest = re.split(r"^(NEEDS = \{.*?\})$", text, maxsplit=1, flags=re.M | re.S)
    code = re.sub(r"\b(pan_documents\w*|pan\.documents\.setup)\b", "", rest)
    used = set(re.findall(r"\b_?pan_\w+", code))
    needs = {}
    exec(block, needs)
    assert used and used == set(" ".join(needs["NEEDS"].values()).split())
    assert rest.index("kept.needs(") < rest.index("env[")  # before anything is written


def test_what_a_loaded_file_shows_is_saved_before_the_clean_up():
    files = Files()
    k = kept(Cursor([(7, 70, "oom:hr.payslip"), (8, 80, "oom:x")]), dms__file=files)
    k.adopt_files()
    assert files.adopted == [(7, 70, ("oom:hr.payslip",)), (8, 80, ("oom:x",))]
    kept().adopt_files()  # no Documents here: nothing to save

    settle = (HERE / "settle.py").read_text()
    assert settle.index("kept.adopt_files()") < settle.index('"=like", "oom:%"')
