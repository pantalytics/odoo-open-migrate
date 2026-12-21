import hashlib
import io
import json
import zipfile

import pytest

from odoo_open_migrate import oca
from odoo_open_migrate.job import App

WHEEL_URL = "https://files.pythonhosted.org/packages/ab/cd/odoo_addon_web_responsive-19.0.1.0.0-py3-none-any.whl"


def wheel(module="web_responsive", version="19.0.1.0.0", extra=None) -> bytes:
    """A small wheel shaped like OCA's: odoo/addons/<module>/ and the dist-info."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        base = f"odoo/addons/{module}/"
        zf.writestr(base + "__manifest__.py", repr({"name": "Web", "version": version}))
        zf.writestr(base + "__init__.py", "")
        zf.writestr(base + "static/src/x.js", "// js")
        zf.writestr("odoo_addon_web_responsive-19.0.1.0.0.dist-info/METADATA", "Name: x")
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


class PyPI:
    """Answers the release JSON and the wheel; keeps what was asked."""

    def __init__(self, data: bytes, *, digest=None, url=WHEEL_URL, packagetype="bdist_wheel"):
        self.data = data
        self.digest = digest or hashlib.sha256(data).hexdigest()
        self.url = url
        self.packagetype = packagetype
        self.asked: list[str] = []

    def __call__(self, url, limit):
        self.asked.append(url)
        if url.startswith("https://pypi.org/pypi/"):
            return json.dumps(
                {
                    "urls": [
                        {"packagetype": "sdist", "filename": "x.tar.gz", "url": "https://x"},
                        {
                            "packagetype": self.packagetype,
                            "filename": "odoo_addon_web_responsive-19.0.1.0.0-py3-none-any.whl",
                            "url": self.url,
                            "digests": {"sha256": self.digest},
                        },
                    ]
                }
            ).encode()
        assert url == self.url
        return self.data


def app(version="19.0.1.0.0"):
    return App("web_responsive", "oca", state="found", source="oca", version=version)


def test_fetch_puts_the_release_where_the_hops_find_it(tmp_path):
    pypi = PyPI(wheel())
    out = oca.fetch(tmp_path, app(), "19.0", get=pypi)
    assert out.state == "found" and out.source == "oca"
    assert pypi.asked == [
        "https://pypi.org/pypi/odoo-addon-web-responsive/19.0.1.0.0/json",
        WHEEL_URL,
    ]
    folder = tmp_path / "code" / "web_responsive" / "web_responsive"
    assert (folder / "__manifest__.py").is_file()
    assert (folder / "static" / "src" / "x.js").is_file()
    assert not (tmp_path / "code" / "web_responsive" / "odoo").exists()
    # only the module, no workspace left
    assert sorted(p.name for p in (tmp_path / "code").iterdir()) == ["web_responsive"]


@pytest.mark.parametrize(
    ("pypi", "words"),
    [
        (PyPI(wheel(), digest="0" * 64), "SHA-256"),
        (PyPI(wheel(), url="https://evil.example/x.whl"), "files.pythonhosted.org"),
        (PyPI(wheel(), packagetype="sdist"), "no wheel"),
        (PyPI(wheel(module="other_module")), "holds no odoo/addons/web_responsive/"),
        (PyPI(wheel(version="18.0.1.0.0")), "not 19.0"),
        (PyPI(wheel(extra={"odoo/addons/web_responsive/../../../x": "x"})), "outside"),
        (PyPI(b"not a zip"), "cannot be unpacked"),
    ],
    ids=["digest", "host", "no_wheel", "no_module", "version", "traversal", "not_a_zip"],
)
def test_every_failure_is_oca_fetch_failed(tmp_path, pypi, words):
    with pytest.raises(oca.FetchFailed) as exc:
        oca.fetch(tmp_path, app(), "19.0", get=pypi)
    assert exc.value.reason == "oca_fetch_failed"
    assert words in exc.value.detail
    assert not (tmp_path / "code" / "web_responsive").exists()


def test_pypi_not_answering_is_oca_fetch_failed(monkeypatch):
    def down(*_args, **_kwargs):
        raise OSError("no route to host")

    monkeypatch.setattr(oca.urllib.request, "urlopen", down)
    with pytest.raises(oca.FetchFailed) as exc:
        oca.http_get("https://pypi.org/pypi/x/1/json", 10)
    assert exc.value.reason == "oca_fetch_failed"
