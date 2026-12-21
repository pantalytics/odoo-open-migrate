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


def test_no_way_is_named():
    with pytest.raises(NoWay) as exc:
        sort_apps({"base": "19.0"}, "19.0", "19.0", pypi=lambda n: [])
    assert exc.value.reason == "too_new"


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
