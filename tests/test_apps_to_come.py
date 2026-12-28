"""Apps of ours whose code is not public yet: data/enterprise_next.json."""

import json
from pathlib import Path

from odoo_open_migrate.community import coverage


def upcoming():
    data = Path(coverage.__file__).parents[1] / "data"
    return json.loads((data / "enterprise_next.json").read_text())


def test_an_app_to_come_counts_once_its_code_is_there():
    next_ = {
        "apps": {
            "voip": {"install": ["pan_phone"], "repos": ["https://oca/t"], "note": "new"},
            "both": {"install": ["pan_phone", "pan_gone"], "repos": [], "note": "new"},
        }
    }
    home = "https://ours/phone"
    ours, pins = {"pan_phone": home}, {home, "https://oca/t"}
    assert coverage.arrived(next_, ours, pins) == {
        "voip": {"install": ["pan_phone"], "repos": [home, "https://oca/t"], "note": "new"}
    }
    assert coverage.arrived(next_, {}, pins) == {}  # not ours yet
    assert coverage.arrived(next_, ours, {home}) == {}  # not everything has a pin
    assert coverage.arrived(next_, ours, {"https://oca/t"}) == {}


def test_the_apps_to_come_are_whole():
    keys = {"app", "verdict", "install", "repos", "note"}
    for key, entry in upcoming()["apps"].items():
        assert set(entry) == keys and entry["install"], key
        assert entry["note"].endswith(".") and "\u2014" not in entry["note"], key
        assert all("/OCA/" in url for url in entry["repos"]), key  # ours is named by ours.json
        assert key in coverage.table()["apps"] or key in upcoming()["modules"].values(), key
