"""Every refusal is a fixed word a program can branch on, so API.md (or a page of docs/ for
the settings) names it, and CLAUDE.md's layout names every file."""

import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
CODE = ROOT / "odoo_open_migrate"
RAISES = re.compile(r"Error|Refused|BadFix")
WORD = re.compile(r"[a-z0-9]+(_[a-z0-9]+)+")
# FakeRunner's own: no job sees it.
INSIDE = {"no_snapshot"}


def words() -> dict[str, str]:
    """{word: where} of every named refusal raised with its word written out."""
    found = {}
    for path in CODE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            first = node.args[0]
            word = str(first.value) if isinstance(first, ast.Constant) else ""
            if RAISES.search(name) and WORD.fullmatch(word):
                found.setdefault(word, f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


def test_every_refusal_is_in_the_contract():
    said = (ROOT / "API.md").read_text(encoding="utf-8")
    said += "".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "docs").glob("*.md")))
    known = set(re.findall(r"\w+", said)) | INSIDE
    assert {w: at for w, at in words().items() if w not in known} == {}


def test_every_file_is_in_the_layout():
    layout = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    listed = subprocess.run(
        ["git", "ls-files", "odoo_open_migrate", "scripts"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    folders = ("screens/", "keep/", "deviations/", "loads/", "openupgrade_20/")
    files = [p for p in listed if p.endswith(".py") and not any(f in p for f in folders)]
    names = {Path(p).name for p in files} - {"__init__.py", "__main__.py"}
    assert sorted(n for n in names if n not in layout) == []
