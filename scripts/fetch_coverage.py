"""Refresh OpenUpgrade's coverage tables in odoo_open_migrate/data/.

    python scripts/fetch_coverage.py            # every hop we support
    python scripts/fetch_coverage.py 18         # only 18.0 to 19.0

For each hop it asks GitHub which commit the target branch of OCA/OpenUpgrade
is on, downloads `docsource/modules<from>0-<to>0.rst` at that commit, parses
it and writes `data/<from>-<to>.json` with the URL, the commit and today's
date, and the modules that commit's apriori.py renames to one that is
not Odoo's. Run it by hand and commit the result; nothing fetches at run time.
"""

import datetime
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from odoo_open_migrate.coverage import parse_renamed, parse_rst  # noqa: E402

REPO = "https://github.com/OCA/OpenUpgrade"
RAW = "https://raw.githubusercontent.com/OCA/OpenUpgrade/{commit}/docsource/modules{a}0-{b}0.rst"
APRIORI = (
    "https://raw.githubusercontent.com/OCA/OpenUpgrade/{commit}/openupgrade_scripts/apriori.py"
)
HOPS = (16, 17, 18)


def branch_commit(branch: str) -> str:
    out = subprocess.run(
        ["git", "ls-remote", REPO, f"refs/heads/{branch}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    if not out:
        raise SystemExit(f"branch {branch} not found on {REPO}")
    return out[0]


def fetch(source: int) -> Path:
    target = source + 1
    commit = branch_commit(f"{target}.0")
    url = RAW.format(commit=commit, a=source, b=target)
    with urllib.request.urlopen(url, timeout=60) as resp:
        text = resp.read().decode("utf-8")
    rows = parse_rst(text)
    with urllib.request.urlopen(APRIORI.format(commit=commit), timeout=60) as resp:
        renamed = parse_renamed(resp.read().decode("utf-8"), rows)
    data = {
        "hop": f"{source}.0 to {target}.0",
        "source_url": url,
        "page": f"https://oca.github.io/OpenUpgrade/coverage_analysis/modules{source}0-{target}0.html",
        "branch": f"{target}.0",
        "commit": commit,
        "fetched": datetime.date.today().isoformat(),
        "modules": {
            name: {
                "status": row.status,
                "note": row.note,
                **({"new": True} if row.new else {}),
                **({"removed": True} if row.removed else {}),
            }
            for name, row in sorted(rows.items())
        },
        "renamed": renamed,
    }
    path = ROOT / "odoo_open_migrate" / "data" / f"{source}-{target}.json"
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    covered = sum(1 for r in rows.values() if r.covered)
    print(f"{data['hop']}: {len(rows)} modules, {covered} covered, commit {commit[:12]}")
    return path


def main(argv: list[str]) -> None:
    hops = [int(a) for a in argv] or list(HOPS)
    for source in hops:
        fetch(source)


if __name__ == "__main__":
    main(sys.argv[1:])
