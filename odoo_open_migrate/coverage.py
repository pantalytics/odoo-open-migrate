"""OpenUpgrade's module coverage, one table per hop.

OCA/OpenUpgrade publishes, on each target branch, a page per hop
(`docsource/modules180-190.rst` on branch 19.0) with a row per module: its
name, a status (`Done`, `Nothing to do`, or empty when nobody analysed it)
and a note. A row marked `|del|` is a module that no longer exists on the
target version; its note says where it went ("Merged into account.",
"Renamed to project_todo."). A row marked `|new|` is a module that first
appears on the target version.

`scripts/fetch_coverage.py` reads those pages into `data/<from>-<to>.json`
with the URL and commit they came from. Beside them it keeps `renamed`: the
modules a hop renames to one that is not Odoo's, from the same commit's
`openupgrade_scripts/apriori.py`. Odoo drops such a module, or OCA renames its
own; its code then comes from OCA. This module parses the page and
reads the data files; it never fetches anything itself.
"""

import ast
import json
import re
from dataclasses import dataclass, field
from importlib import resources

COVERED = ("Done", "Nothing to do")

_MOVED = re.compile(r"^(?:Merged|Renamed) into ([a-z0-9_]+)\.?$|^Renamed to ([a-z0-9_]+)\.?$")
_MARK = re.compile(r"^\|(new|del)\|\s+")


@dataclass(frozen=True)
class Row:
    module: str
    status: str
    note: str
    new: bool = False
    removed: bool = False

    @property
    def covered(self) -> bool:
        return self.status in COVERED

    @property
    def moved_to(self) -> str | None:
        """The module this one became on the target version, if the note says."""
        match = _MOVED.match(self.note)
        if not match:
            return None
        return match.group(1) or match.group(2)


def parse_rst(text: str) -> dict[str, Row]:
    """Parse one coverage page.

    A row is `| name | status | note |`. Only the name cell can hold a `|`
    (the `|del|` and `|new|` marks), so the line is cut from the right.
    """
    rows: dict[str, Row] = {}
    for line in text.splitlines():
        line = line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            continue
        parts = line[1:-1].rsplit("|", 2)
        if len(parts) != 3:
            continue
        name, status, note = (p.strip() for p in parts)
        if name == "Module" or "Module" in status:
            continue
        mark = _MARK.match(name)
        flag = mark.group(1) if mark else None
        if mark:
            name = name[mark.end() :].strip()
        if not name:
            continue
        rows[name] = Row(name, status, note, new=flag == "new", removed=flag == "del")
    if not rows:
        raise ValueError("no module rows found: not an OpenUpgrade coverage page")
    return rows


def parse_renamed(apriori: str, rows: dict[str, Row]) -> dict[str, str]:
    """`renamed_modules` of an apriori.py (read, never run), to names not in `rows`."""
    for node in ast.parse(apriori).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "renamed_modules" for t in node.targets
        ):
            renamed = ast.literal_eval(node.value)
            return {old: new for old, new in sorted(renamed.items()) if new not in rows}
    raise ValueError("no renamed_modules found: not an OpenUpgrade apriori.py")


@dataclass(frozen=True)
class Hop:
    source: int
    target: int
    source_url: str
    commit: str
    fetched: str
    rows: dict[str, Row]
    renamed: dict[str, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.source}.0 to {self.target}.0"


def load_hop(source: int) -> Hop:
    """The table for the hop from `source`.0 to the next major."""
    path = resources.files("odoo_open_migrate") / "data" / f"{source}-{source + 1}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise LookupError(f"no coverage table for {source}.0 to {source + 1}.0") from None
    rows = {
        name: Row(name, r["status"], r["note"], r.get("new", False), r.get("removed", False))
        for name, r in raw["modules"].items()
    }
    head = (raw["source_url"], raw["commit"], raw["fetched"])
    return Hop(source, source + 1, *head, rows, raw["renamed"])
