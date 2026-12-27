"""Try one load script on a real Odoo 19.0 Community, with hand-written kept rows.

    python scripts/try_load.py <name> --install pan_helpdesk --addons <dir> [--addons <dir>]

Makes a fresh database, installs the modules, runs `tests/fixtures/kept/<name>.sql`
(it fills `oom_enterprise`, see `KEEP` below), then the load script twice (the second run
must change nothing), then `tests/fixtures/kept/<name>_check.py` in the same shell: plain
asserts on `env`, and on `said`, the notes for the report. Beside or
instead of the rows `<name>_before*.py`, put together, runs in the shell first: for records Odoo
has to make itself, such as an order that ran. With a `<name>_settled.py` settle.py runs too, and
then that. Everything it starts has its own name and is removed. Needs Docker.
--then runs another load script after it, one that needs what the first brought.
--fixture takes other rows for the same script, such as the tables of an older version.
--keep-db leaves the database for a look in the browser and prints how to start Odoo on it.
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from odoo_open_migrate.community import plan  # noqa: E402

LOADS = ROOT / "odoo_open_migrate" / "community"
FIXTURES = ROOT / "tests" / "fixtures" / "kept"
MIRROR = os.environ.get("OOM_IMAGE_PREFIX", "mirror.gcr.io/library/")
CORE = "/usr/lib/python3/dist-packages/odoo/addons"

# A fixture makes a kept table with: CREATE TABLE oom_enterprise.e_<table> (...); then
# SELECT oom_enterprise.keep('<table>');  ('<table>', 'columns') for added columns.
KEEP = """
CREATE SCHEMA oom_enterprise;
CREATE TABLE oom_enterprise.tables (name text PRIMARY KEY, kept text, kind text, model text,
                                    module text);
CREATE TABLE oom_enterprise.carried (name text, id int, PRIMARY KEY (name, id));
CREATE TABLE oom_enterprise.fields (model text, name text, ttype text, relation text, label text,
                                    state text, link text, link_from text, link_to text);
CREATE TABLE oom_enterprise.selections (model text, field text, res_id int, value text);
CREATE TABLE oom_enterprise.views (id int PRIMARY KEY, name text, model text, arch text, why text);
CREATE TABLE oom_enterprise.edited (id int, name text, model text, arch jsonb, base text);
CREATE TABLE oom_enterprise.notes (what text, n bigint);
CREATE FUNCTION oom_enterprise.keep(t text, k text DEFAULT 'table') RETURNS void LANGUAGE sql AS
  $$ INSERT INTO oom_enterprise.tables VALUES (t, 'e_' || t, k, replace(t, '_', '.')) $$;
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--install", required=True)
    ap.add_argument("--addons", action="append", default=[])
    ap.add_argument("--fixture", default="", help="other rows, e.g. documents_17 (default: name)")
    ap.add_argument("--then", action="append", default=[], help="a load script that follows it")
    ap.add_argument("--pip", default="", help="python packages the modules need")
    ap.add_argument("--keep-db", action="store_true")
    a = ap.parse_args()
    fixture = a.fixture or a.name
    net = f"oom-load-{a.name}-{secrets.token_hex(3)}"
    db = f"{net}-db"

    def run(*cmd, **kw):
        return subprocess.run(cmd, text=True, **{"check": True, **kw})

    def psql(sql):
        run(
            "docker",
            "exec",
            "-i",
            db,
            "psql",
            "-qXv",
            "ON_ERROR_STOP=1",
            "-U",
            "odoo",
            "-d",
            "work",
            input=sql,
            stdout=subprocess.DEVNULL,
        )

    # One data folder for every step: a file that one writes, the next has to find.
    mounts, paths = ["-v", f"{net}-data:/var/lib/odoo"], [CORE]
    for i, folder in enumerate(a.addons):
        mounts += ["-v", f"{Path(folder).resolve()}:/mnt/addons/{i}:ro"]
        paths.append(f"/mnt/addons/{i}")
    odoo = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        net,
        "-e",
        f"HOST={db}",
        "-e",
        "USER=odoo",
        "-e",
        "PASSWORD=odoo",
        *mounts,
        f"{MIRROR}odoo:19.0",
        "sh",
        "-c",
    ]
    pip = f"pip install -q --break-system-packages {a.pip} >/dev/null 2>&1; " if a.pip else ""
    base = f"-d work --no-http --db_host={db} -r odoo -w odoo --addons-path={','.join(paths)}"
    try:
        run("docker", "network", "create", net, stdout=subprocess.DEVNULL)
        run(
            "docker",
            "run",
            "-d",
            "--name",
            db,
            "--network",
            net,
            "-e",
            "POSTGRES_USER=odoo",
            "-e",
            "POSTGRES_PASSWORD=odoo",
            "-e",
            "POSTGRES_DB=work",
            f"{MIRROR}postgres:16",
            "-c",
            "fsync=off",
            stdout=subprocess.DEVNULL,
        )
        for _ in range(60):
            if not subprocess.run(
                ["docker", "exec", db, "pg_isready", "-qU", "odoo", "-d", "work"], check=False
            ).returncode:
                break
            time.sleep(1)
        time.sleep(2)  # the image restarts PostgreSQL once after its first start
        run(*odoo, f"{pip}odoo {base} --stop-after-init --log-level=warn -i {a.install}")
        rows = FIXTURES / f"{fixture}.sql"
        before = [f.read_text() for f in sorted(FIXTURES.glob(f"{fixture}_before*.py"))]
        psql(KEEP + (rows.read_text() if rows.exists() else ""))
        prelude = (LOADS / "kept.py").read_text()
        check = (FIXTURES / f"{fixture}_check.py").read_text()
        todo = [prelude + plan.load_script(name) for name in (a.name, *a.then)] * 2
        if before:
            todo.insert(0, "\n".join(before) + f"\nprint('OOM before {fixture} ok')\n")
        todo.append(prelude + check + f"\nprint('OOM check {fixture} ok')\n")
        settled = FIXTURES / f"{fixture}_settled.py"
        if settled.exists():  # what has to be true after settle.py too
            todo.append(prelude + (LOADS / "settle.py").read_text())
            todo.append(settled.read_text() + f"\nprint('OOM settled {fixture} ok')\n")
        said = []
        for text in todo:
            # exec: a script, not lines typed at a prompt, so blocks and errors behave
            wrapped = f"said = {said!r}; exec(compile({text!r}, '{a.name}', 'exec'), globals())\n"
            out = run(
                *odoo,
                f"{pip}odoo shell {base} --log-level=warn",
                input=wrapped,
                capture_output=True,
                check=False,  # its own words come out below
            )
            told = [ln for ln in out.stdout.splitlines() if ln.startswith("OOM")]
            print("\n".join(told))
            for line in told:
                if line.startswith("OOM load "):
                    said += json.loads(line.removeprefix("OOM load "))["notes"]
            if out.returncode or not told:
                print(out.stdout[-3000:], out.stderr[-6000:])
                return 1
        if a.keep_db:
            print(f"kept: network {net}, database container {db}, addons {','.join(paths)}")
        return 0
    finally:
        if not a.keep_db:
            subprocess.run(["docker", "rm", "-fv", db], check=False, stdout=subprocess.DEVNULL)
            for kind, name in (("network", net), ("volume", f"{net}-data")):
                subprocess.run(["docker", kind, "rm", name], check=False, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(main())
