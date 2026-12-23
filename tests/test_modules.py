import io
import json
import urllib.error

import pytest

from odoo_open_migrate import modules
from odoo_open_migrate.hops import NoWay
from odoo_open_migrate.modules import (
    Unreachable,
    oca_release,
    odoo_modules_not_analysed,
    pypi_releases,
    sort_apps,
)

INSTALLED = {
    "base": "16.0.1.3",
    "account": "16.0.1.2",
    "account_sequence": "16.0.1.0",  # merged into account on 16 to 17
    "l10n_nl": "16.0.3.0",
    "web_responsive": "16.0.1.0.0",
    "partner_firstname": "16.0.1.0.0",
    "my_custom_module": "16.0.1.0",
}

RELEASES = {
    "web_responsive": ["18.0.1.0.0", "19.0.1.0.0", "19.0.1.0.2", "19.0.1.1.0.99.dev3"],
    "partner_firstname": ["16.0.1.0.0", "17.0.1.0.0"],
}


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(modules, "_cache", {})


def fake_pypi(asked):
    def pypi(name):
        asked.append(name)
        return RELEASES.get(name, [])

    return pypi


def test_odoo_modules_are_not_apps_and_oca_is_found():
    asked = []
    apps = sort_apps(INSTALLED, "16.0", "19.0", pypi=fake_pypi(asked))
    assert sorted(asked) == ["my_custom_module", "partner_firstname", "web_responsive"]
    by = {a.module: a for a in apps}
    assert list(by) == ["my_custom_module", "partner_firstname", "web_responsive"]
    oca = by["web_responsive"]
    assert (oca.kind, oca.state, oca.source, oca.version) == ("oca", "found", "oca", "19.0.1.0.2")
    for name in ("partner_firstname", "my_custom_module"):
        app = by[name]
        assert (app.kind, app.state, app.source, app.version) == ("other", "needs_code", "", "")
        assert "19.0" in app.detail and "\u2014" not in app.detail


def test_one_hop_only_reads_that_hop():
    apps = sort_apps({"account": "18.0.1.0", "x_mod": "18.0.1"}, "18.0", "19.0", pypi=lambda n: [])
    assert [a.module for a in apps] == ["x_mod"]


def test_a_module_odoo_dropped_and_oca_took_over_is_an_oca_app():
    """17.0 to 18.0 renames it to OCA's; without that code it stays `to upgrade` for good."""
    old, new = "spreadsheet_dashboard_purchase", "spreadsheet_dashboard_purchase_oca"
    pypi = {new: ["18.0.1.0.0", "19.0.1.1.0"]}
    installed = {"base": "16.0.1.3", old: "16.0.1.0"}
    (app,) = sort_apps(installed, "16.0", "19.0", pypi=lambda n: pypi.get(n, []))
    assert (app.module, app.was, app.kind, app.version) == (new, old, "oca", "19.0.1.1.0")
    assert odoo_modules_not_analysed(installed, "16.0", "19.0") == []
    # Until 17.0 it is still Odoo's own.
    assert sort_apps(installed, "16.0", "17.0", pypi=lambda n: []) == []


def test_an_app_oca_renamed_is_looked_up_under_its_new_name():
    asked = []
    (app,) = sort_apps({"commission": "17.0.1.0.0"}, "17.0", "19.0", pypi=fake_pypi(asked))
    assert asked == ["commission_oca"]
    assert (app.module, app.was, app.state) == ("commission_oca", "commission", "needs_code")


def test_no_way_is_named():
    with pytest.raises(NoWay) as exc:
        sort_apps({"base": "20.0"}, "20.0", "19.0", pypi=lambda n: [])
    assert exc.value.reason == "too_new"


def test_on_the_target_already_an_enterprise_backup_still_sorts_its_apps():
    """No version hop, only Enterprise off (enterprisesteps.py)."""
    apps = sort_apps({"base": "19.0", "x_own": "19.0"}, "19.0", "19.0", pypi=lambda n: [])
    assert [(a.module, a.kind) for a in apps] == [("x_own", "other")]
    assert odoo_modules_not_analysed({"base": "19.0"}, "19.0", "19.0") == []


def test_on_the_target_only_the_targets_own_modules_are_odoos():
    """hr_contract went into hr in 19.0: a database on 19.0 that still has it has no code for it."""
    installed = {"base": "19.0", "hr": "19.0", "l10n_gp": "19.0", "hr_contract": "18.0"}
    apps = sort_apps(installed, "19.0", "19.0", pypi=lambda n: [])
    assert [(a.module, a.state) for a in apps] == [("hr_contract", "needs_code")]


def not_asked(name):
    raise AssertionError(f"{name} is Odoo's own")


@pytest.mark.parametrize("source, name", [("18.0", "l10n_sk_peppol"), ("17.0", "l10n_mr")])
def test_odoos_own_module_openupgrade_does_not_list_needs_no_code(source, name):
    installed = {"base": source, name: source}
    assert sort_apps(installed, source, "19.0", pypi=not_asked) == []
    hop = f"{source} to {int(source[:2]) + 1}.0"
    assert odoo_modules_not_analysed(installed, source, "19.0") == [{"module": name, "hop": hop}]
    assert sort_apps({name: "19.0"}, "19.0", "19.0", pypi=not_asked) == []


def test_a_move_openupgrade_makes_without_a_row_is_followed():
    """17.0 to 18.0 renames payment_ogone to payment_worldline; its page does not say so."""
    installed = {"payment_ogone": "17.0", "account_debit_note_sequence": "17.0"}
    assert sort_apps(installed, "17.0", "19.0", pypi=not_asked) == []
    found = odoo_modules_not_analysed(installed, "17.0", "19.0")
    assert {f["module"] for f in found} == set(installed)


@pytest.mark.parametrize(
    "name, source, since",
    [
        ("payment_alipay", "17.0", "18.0"),  # not on OpenUpgrade's page
        ("pos_mercury", "16.0", "18.0"),  # on it, as removed, going nowhere
        ("hr_contract", "19.0", "19.0"),  # still installed on the target
    ],
)
def test_a_module_odoo_dropped_asks_for_code_and_says_why(name, source, since):
    (app,) = sort_apps({name: source}, source, "19.0", pypi=lambda n: [])
    assert (app.module, app.kind, app.state) == (name, "other", "needs_code")
    assert app.detail.startswith(f"Odoo {since} does not have it any more")
    assert odoo_modules_not_analysed({name: source}, source, "19.0") == []
    assert sort_apps({name: source}, source, "19.0", pypi=lambda n: ["19.0.1.0.0"])[0].kind == "oca"


def test_every_module_of_odoo_has_a_place_on_every_way():
    """Odoo's code on the target, or a named version that dropped it: never `not Odoo's`."""
    for source in (16, 17, 18, 19):
        for target in range(source, 20):
            for name in modules.community_modules(f"{source}.0"):
                found = modules.place(name, f"{source}.0", f"{target}.0")
                assert found.odoo or found.dropped, (name, source, target)


def test_oca_release_takes_newest_final_of_the_series():
    assert oca_release(["19.0.1.0.9", "19.0.1.0.10", "190.0.1"], "19.0") == "19.0.1.0.10"
    assert oca_release(["19.0.2.0.0.99.dev1"], "19.0") == ""
    assert oca_release([], "19.0") == ""


def test_not_analysed_odoo_modules_are_listed_with_their_hop():
    found = odoo_modules_not_analysed(INSTALLED, "16.0", "19.0")
    assert {"module": "l10n_nl", "hop": "16.0 to 17.0"} in found
    assert all(f["module"] in INSTALLED for f in found)
    assert "my_custom_module" not in [f["module"] for f in found]


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_default_pypi_reads_releases(monkeypatch):
    seen = {}

    def urlopen(request, timeout):
        seen["url"], seen["timeout"] = request.full_url, timeout
        return _Response(json.dumps({"releases": {"19.0.1.0.0": [], "18.0.1.0.0": []}}).encode())

    monkeypatch.setattr(modules.urllib.request, "urlopen", urlopen)
    assert sorted(pypi_releases("web_responsive")) == ["18.0.1.0.0", "19.0.1.0.0"]
    assert seen == {"url": "https://pypi.org/pypi/odoo-addon-web-responsive/json", "timeout": 10}


def _raise(exc):
    def urlopen(request, timeout):
        raise exc

    return urlopen


def test_default_pypi_404_is_no_package(monkeypatch):
    err = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
    monkeypatch.setattr(modules.urllib.request, "urlopen", _raise(err))
    assert pypi_releases("nope") == []


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.HTTPError("u", 503, "Unavailable", {}, None),
        urllib.error.URLError("no route"),
        TimeoutError("slow"),
    ],
)
def test_default_pypi_other_failures_are_named(monkeypatch, exc):
    monkeypatch.setattr(modules.urllib.request, "urlopen", _raise(exc))
    with pytest.raises(Unreachable) as caught:
        pypi_releases("web_responsive")
    assert caught.value.reason == "pypi_unreachable"


def test_pypi_answers_are_kept_ten_minutes_and_failures_are_not(monkeypatch):
    asked = []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        return _Response(json.dumps({"releases": {"19.0.1.0.0": []}}).encode())

    monkeypatch.setattr(modules.urllib.request, "urlopen", urlopen)
    clock = [1000.0]
    monkeypatch.setattr(modules.time, "monotonic", lambda: clock[0])
    assert pypi_releases("web_responsive") == ["19.0.1.0.0"]
    assert pypi_releases("web_responsive") == ["19.0.1.0.0"]
    assert len(asked) == 1
    clock[0] += modules.CACHE_SECONDS + 1
    pypi_releases("web_responsive")
    assert len(asked) == 2
    monkeypatch.setattr(modules.urllib.request, "urlopen", _raise(TimeoutError("slow")))
    with pytest.raises(Unreachable):
        pypi_releases("partner_firstname")
    assert "partner_firstname" not in modules._cache


def test_a_pypi_answer_past_the_cap_is_not_read(monkeypatch):
    monkeypatch.setattr(modules, "PYPI_MAX_BYTES", 100)
    big = json.dumps({"releases": {f"19.0.1.0.{i}": [] for i in range(50)}}).encode()
    monkeypatch.setattr(modules.urllib.request, "urlopen", lambda request, timeout: _Response(big))
    with pytest.raises(Unreachable) as caught:
        pypi_releases("web_responsive")
    assert caught.value.reason == "pypi_unreachable"


def test_pypi_is_asked_about_several_apps_at_once():
    import threading

    gate = threading.Barrier(3, timeout=5)

    def pypi(name):
        gate.wait()  # only passes when three questions are out at the same time
        return []

    apps = sort_apps({"base": "16.0.1", "x_a": "1", "x_b": "1", "x_c": "1"}, "16.0", "19.0", pypi)
    assert [a.module for a in apps] == ["x_a", "x_b", "x_c"]
