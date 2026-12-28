"""Pin every open app repository to the newest commit of its 19.0 branch.

    python scripts/pin_open_apps.py [<repository name> ...]

Writes `odoo_open_migrate/community/repos.json` for the repositories in
`data/enterprise.json` and the apps of `data/enterprise_next.json` whose modules
`data/ours.json` knows: all of them, or only the ones named. Refuses when one of ours has a
module that `data/ours.json` does not know. Run by hand, try the result
with `scripts/try_enterprise.py 19.0 --open-apps`, commit it; nothing moves at run time.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "odoo_open_migrate"
PINS = DATA / "community" / "repos.json"
BRANCH = "refs/heads/19.0"
OWNER = "https://github.com/pantalytics/"
# These need a module of Enterprise, so they go with it and are nobody's code to fetch.
WITH_ENTERPRISE = {"pan_style_pro_enterprise", "pan_style_pro_knowledge"}


def modules(checkout: Path, commit: str = "HEAD") -> set[str]:
    """The modules at the root of a repository, as the commit has them."""
    cmd = ["git", "-C", str(checkout), "ls-tree", "-r", "--name-only", commit]
    listed = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.split("\n")
    return {p.split("/")[0] for p in listed if p.endswith("/__manifest__.py") and p.count("/") == 1}


def unknown(url: str, found: set[str]) -> set[str]:
    """Of the modules of a repository of ours, those that ours.json has not, or elsewhere."""
    ours = json.loads((DATA / "data" / "ours.json").read_text())
    return {m for m in found - WITH_ENTERPRISE if ours.get(m) != url}


def fetched(url: str) -> set[str]:
    with tempfile.TemporaryDirectory() as folder:
        clone = ["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout"]
        subprocess.run([*clone, "--branch", "19.0", url, folder], check=True)
        return modules(Path(folder))


def main() -> int:
    table = json.loads((DATA / "data" / "enterprise.json").read_text())
    pins = json.loads(PINS.read_text())
    urls = {url for app in table["apps"].values() for url in app["repos"]}
    # An app that is to come counts from the moment ours.json knows its modules.
    ours = json.loads((DATA / "data" / "ours.json").read_text())
    for app in json.loads((DATA / "data" / "enterprise_next.json").read_text())["apps"].values():
        homes = [ours.get(m) for m in app["install"] if m.startswith("pan_")]
        urls |= {*homes, *app["repos"]} if all(homes) else set()
    urls = sorted(urls)
    only, repos = set(sys.argv[1:]), {}
    for url in urls:
        if only and url.split("/")[-1] not in only and url in pins["repos"]:
            repos[url] = pins["repos"][url]
            continue
        out = subprocess.run(["git", "ls-remote", url, BRANCH], capture_output=True, text=True)
        if out.returncode != 0 or not out.stdout:
            print(f"{url} has no branch 19.0: {out.stderr.strip()}", file=sys.stderr)
            return 1
        repos[url] = out.stdout.split()[0]
        if url.startswith(OWNER) and (new := unknown(url, fetched(url))):
            print(f"{url}: add {', '.join(sorted(new))} to data/ours.json", file=sys.stderr)
            return 1
        print(url, pins["repos"].get(url, "new")[:12], "->", repos[url][:12])
    PINS.write_text(json.dumps(pins | {"repos": repos}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
