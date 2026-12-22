"""Our scripts for a target OpenUpgrade has none for, and that nobody can pick it yet."""

import ast
import re

import pytest

from odoo_open_migrate import hops
from odoo_open_migrate.runner import RunError, ownscripts

ROOT = ownscripts.folder("20.0")
SCRIPTS = sorted(ROOT.glob("*/*/*.py"))


def test_trial_major_only_when_asked_for():
    with pytest.raises(hops.NoWay) as err:
        hops.plan(19, 20)
    assert err.value.reason == "target_unsupported"
    assert hops.plan(18, 20, trial=True) == [("18.0", "19.0"), ("19.0", "20.0")]
    assert 20 not in hops.targets(16) and 20 not in hops.targets(19)


def test_none_for_a_target_openupgrade_covers(tmp_path):
    assert ownscripts.folder("19.0") is None
    assert ownscripts.place(tmp_path, "19.0", tmp_path) is None


def test_overlap_with_openupgrade_stops(tmp_path):
    theirs = tmp_path / "ou" / "openupgrade_scripts" / "scripts" / "account" / "20.0.1.6"
    theirs.mkdir(parents=True)
    (theirs / "post-migration.py").write_text("")
    with pytest.raises(RunError) as err:
        ownscripts.place(tmp_path / "job", "20.0", tmp_path / "ou")
    assert err.value.reason == "own_scripts_overlap"
    assert "account/20.0.1.6" in err.value.detail


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_script_is_in_openupgrade_style(path):
    text = path.read_text()
    assert path.name in ("pre-migration.py", "post-migration.py", "end-migration.py")
    assert re.fullmatch(r"20\.0(\.\d+)+", path.parent.name)
    assert "License AGPL-3.0 or later" in text.splitlines()[1]
    functions = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)]
    assert functions[-1].name == "migrate" and functions[-1].decorator_list
    named = {n.id for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Name)}
    assert not [f.name for f in functions[:-1] if f.name not in named], "never called"
