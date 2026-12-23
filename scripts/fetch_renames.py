"""Refresh odoo_open_migrate/data/renames.json: what OpenUpgrade renames on each hop.

    python scripts/fetch_renames.py <folder with the OpenUpgrade checkouts>

Read from the literals in OpenUpgrade's migration scripts (never run) at the commit each
data/<from>-<to>.json is pinned to: fields and columns that get
another name, and the xml ids of user groups that do. The quality checks
(compare_values.py) use it to find the column a value went to. Run by hand, commit the result.
"""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "odoo_open_migrate" / "data"
HOPS = ("16-17", "17-18", "18-19")


def literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        return None


def values(tree):
    """Every literal list, tuple or dict in the script, wherever it stands."""
    for node in ast.walk(tree):
        if isinstance(node, ast.List | ast.Dict | ast.Tuple):
            found = literal(node)
            if found:
                yield found


def is_name(text) -> bool:
    return isinstance(text, str) and text.replace("_", "").replace(".", "").isalnum()


def read(path: Path, out: dict) -> None:
    for value in values(ast.parse(path.read_text())):
        if isinstance(value, dict):  # {table: [(old, new)]}, new None: kept as a legacy column
            for table, pairs in value.items():
                if not is_name(table) or not isinstance(pairs, list):
                    continue
                for pair in pairs:
                    if isinstance(pair, tuple) and len(pair) == 2 and all(map(is_name, pair)):
                        out["columns"].setdefault(table.replace(".", "_"), {})[pair[0]] = pair[1]
        elif isinstance(value, list):
            for row in value:
                if not isinstance(row, tuple) or not all(map(is_name, row)):
                    continue
                if len(row) == 4 and row[0].replace(".", "_") == row[1]:
                    out["columns"].setdefault(row[1], {})[row[2]] = row[3]
                elif len(row) == 2 and all(".group_" in name for name in row):
                    out["groups"][row[0]] = row[1]


def main(cache: Path) -> None:
    result = {}
    for hop in HOPS:
        commit = json.loads((DATA / f"{hop}.json").read_text())["commit"]
        out = {"commit": commit, "columns": {}, "groups": {}}
        for path in sorted(
            cache.glob(f"OpenUpgrade-{commit}/openupgrade_scripts/scripts/*/*/*.py")
        ):
            read(path, out)
        old, new = (f"{v}.0" for v in hop.split("-"))
        result[f"{old} to {new}"] = out
    (DATA / "renames.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
