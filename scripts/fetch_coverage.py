"""Refresh OpenUpgrade's coverage tables and Odoo's module lists in odoo_open_migrate/data/.

    python scripts/fetch_coverage.py              # every hop we support, and Odoo's lists
    python scripts/fetch_coverage.py 18           # only 18.0 to 19.0
    python scripts/fetch_coverage.py 18@<commit>  # the same, read at that OpenUpgrade commit
    python scripts/fetch_coverage.py odoo         # only Odoo's lists
    python scripts/fetch_coverage.py themes       # only the names of Odoo's website themes

For each hop it asks GitHub which commit the target branch of OCA/OpenUpgrade
is on, downloads `docsource/modules<from>0-<to>0.rst` at that commit, parses
it and writes `data/<from>-<to>.json` with the URL, the commit and today's
date, and from that commit's apriori.py the modules it renames to one that is
not Odoo's (`renamed`) and Odoo's own that move without a row on the page (`moved`).

OpenUpgrade's page does not name every module of Odoo Community. The whole list is
Odoo's own repository: per version `data/odoo-<series>.json` holds the folders under
`addons/` and `odoo/addons/` on that branch, with the commit, and under `removed` the
modules the branch had after its release and has no longer. Only names are read, with a
clone that fetches no file contents. Odoo's website themes have a repository of their own:
`data/themes.json` holds their names per version, with the commit their code is fetched at.

Run it by hand and commit the result; nothing fetches at run time.
"""

import datetime
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from odoo_open_migrate.coverage import load_odoo, parse_moved, parse_renamed, parse_rst  # noqa: E402
from odoo_open_migrate.themes import REPO as THEMES  # noqa: E402

REPO = "https://github.com/OCA/OpenUpgrade"
RAW = "https://raw.githubusercontent.com/OCA/OpenUpgrade/{commit}/docsource/modules{a}0-{b}0.rst"
APRIORI = (
    "https://raw.githubusercontent.com/OCA/OpenUpgrade/{commit}/openupgrade_scripts/apriori.py"
)
HOPS = (16, 17, 18)
ODOO = "https://github.com/odoo/odoo"
SERIES = (16, 17, 18, 19)
FOLDERS = ("addons/", "odoo/addons/")
DEPTH = 30_000  # commits; must reach the branch's release (a year of 18.0 is about 11,000)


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


def git(folder: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True, text=True)
    return done.stdout


def fetch_odoo(major: int) -> Path:
    """Odoo Community's modules on one branch, and those it dropped since its release."""
    series = f"{major}.0"
    with tempfile.TemporaryDirectory() as folder:
        clone = ["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout"]
        clone += ["--single-branch", f"--depth={DEPTH}", "--branch", series, ODOO, folder]
        subprocess.run(clone, check=True)
        commit = git(folder, "rev-parse", "HEAD").strip()
        tree = git(folder, "ls-tree", "HEAD", *FOLDERS).splitlines()
        modules = {line.split("\t")[1].split("/")[-1] for line in tree if " tree " in line}
        found = git(folder, "log", "--format=%H", f"--grep=^\\[REL\\] {major}\\.0").split()
        if not found:
            raise SystemExit(f"the release of {series} is not in the last {DEPTH} commits")
        # The newest one: 16.0 was cut ([REL] 16.0) three weeks before it came out ([REL] 16.0
        # FINAL), and a module went to Enterprise in between.
        gone = git(
            folder,
            *("log", "--no-renames", "--diff-filter=D", "--name-only", "--format="),
            *(f"{found[0]}..HEAD", "--", *(f"{f}*/__manifest__.py" for f in FOLDERS)),
        )
        removed = {path.split("/")[-2] for path in gone.split()} - modules
    data = {
        "series": series,
        "source_url": f"{ODOO}/tree/{commit}",
        "branch": series,
        "commit": commit,
        "fetched": datetime.date.today().isoformat(),
        "modules": sorted(modules),
        "removed": sorted(removed),
    }
    path = ROOT / "odoo_open_migrate" / "data" / f"odoo-{series}.json"
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"Odoo {series}: {len(modules)} modules, removed {sorted(removed)}, {commit[:12]}")
    return path


def fetch_themes() -> Path:
    """Odoo's own website themes per version: the folders with a manifest, and the commit."""
    series = {}
    for major in SERIES:
        with tempfile.TemporaryDirectory() as folder:
            clone = ["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout", "--depth=1"]
            subprocess.run([*clone, "--branch", f"{major}.0", THEMES, folder], check=True)
            files = git(folder, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
            names = sorted(
                f.split("/")[0] for f in files if re.fullmatch(r"\w+/__manifest__\.py", f)
            )
            commit = git(folder, "rev-parse", "HEAD").strip()
        series[f"{major}.0"] = {"commit": commit, "modules": names}
        print(f"Odoo's themes {major}.0: {len(names)}, {commit[:12]}")
    data = {
        "source_url": THEMES,
        "fetched": datetime.date.today().isoformat(),
        "series": series,
    }
    path = ROOT / "odoo_open_migrate" / "data" / "themes.json"
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return path


def fetch(source: int, commit: str = "") -> Path:
    target = source + 1
    commit = commit or branch_commit(f"{target}.0")
    url = RAW.format(commit=commit, a=source, b=target)
    with urllib.request.urlopen(url, timeout=60) as resp:
        text = resp.read().decode("utf-8")
    rows = parse_rst(text)
    with urllib.request.urlopen(APRIORI.format(commit=commit), timeout=60) as resp:
        apriori = resp.read().decode("utf-8")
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
        "renamed": parse_renamed(apriori, rows),
        "moved": parse_moved(apriori, rows, load_odoo(source).ever),
    }
    path = ROOT / "odoo_open_migrate" / "data" / f"{source}-{target}.json"
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    covered = sum(1 for r in rows.values() if r.covered)
    print(f"{data['hop']}: {len(rows)} modules, {covered} covered, commit {commit[:12]}")
    return path


def main(argv: list[str]) -> None:
    asked = argv or ["odoo", *map(str, HOPS)]
    if "odoo" in asked:  # first: the hops' tables are read against them
        for major in SERIES:
            fetch_odoo(major)
    if "themes" in asked or "odoo" in asked:
        fetch_themes()
    for word in asked:
        if word not in ("odoo", "themes"):
            source, _, commit = word.partition("@")
            fetch(int(source), commit)


if __name__ == "__main__":
    main(sys.argv[1:])
