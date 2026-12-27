"""data/ours.json knows every module of our own repositories."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from odoo_open_migrate.community import coverage

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pin_open_apps  # noqa: E402

OURS = json.loads((ROOT / "odoo_open_migrate" / "data" / "ours.json").read_text())
MAIN = subprocess.run(  # of a worktree too: beside the repository itself
    ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
    cwd=ROOT, capture_output=True, text=True,
).stdout.strip()  # fmt: skip
BESIDE = sorted(Path(MAIN or ROOT / ".git").parent.parent.glob("odoo-open-*/.git"))


def test_every_module_of_ours_that_is_installed_for_enterprise_is_known():
    for app in coverage.table()["apps"].values():
        for module in app["install"]:
            if module.startswith("pan_"):
                assert OURS.get(module) in app["repos"], module


def test_a_new_module_of_ours_is_told(tmp_path):
    def git(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "-C", str(tmp_path), *who, *args], check=True)

    for module in ("pan_barcode", "pan_new", "pan_new/static/other", "docs"):
        (tmp_path / module).mkdir(parents=True)
        name = "index.md" if module == "docs" else "__manifest__.py"
        (tmp_path / module / name).write_text("{}")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "modules")
    url = pin_open_apps.OWNER + "odoo-open-barcode"
    assert pin_open_apps.unknown(url, pin_open_apps.modules(tmp_path)) == {"pan_new"}
    assert pin_open_apps.unknown(url + "-other", {"pan_barcode"}) == {"pan_barcode"}


@pytest.mark.parametrize(
    "checkout",
    [p.parent for p in BESIDE if p.parent.name != "odoo-open-migrate"],
    ids=lambda p: p.name,
)
def test_the_checkouts_beside_this_one_have_no_module_we_do_not_know(checkout):
    if not (found := pin_open_apps.modules(checkout)) & OURS.keys():
        pytest.skip("no module of Migrate's in it")
    assert pin_open_apps.unknown(pin_open_apps.OWNER + checkout.name, found) == set()
