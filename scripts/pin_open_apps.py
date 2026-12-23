"""Pin every open app repository to the newest commit of its 19.0 branch.

    python scripts/pin_open_apps.py [<repository name> ...]

Writes `odoo_open_migrate/community/repos.json` for the repositories in
`data/enterprise.json`: all of them, or only the ones named. Run by hand, try the result
with `scripts/try_enterprise.py 19.0 --open-apps`, commit it; nothing moves at run time.
"""

import json
import subprocess
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "odoo_open_migrate"
PINS = DATA / "community" / "repos.json"
BRANCH = "refs/heads/19.0"


def main() -> int:
    table = json.loads((DATA / "data" / "enterprise.json").read_text())
    pins = json.loads(PINS.read_text())
    urls = sorted({url for app in table["apps"].values() for url in app["repos"]})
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
        print(url, pins["repos"].get(url, "new")[:12], "->", repos[url][:12])
    PINS.write_text(json.dumps(pins | {"repos": repos}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
