"""The pipeline with the real engine modules: modules, sources, oca and compare.

Only the network edges are fake (PyPI's answers, the wheel download) and the
runner's databases (FakeRunner, answering every query with no rows). The
rest is the code that runs on a worker, from upload to done.
"""

import hashlib
import io
import json
import zipfile

from engine_fakes import backup_zip, module_zip

from odoo_open_migrate import modules, oca
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner

WHEEL_URL = "https://files.pythonhosted.org/packages/x/odoo_addon_web_responsive-19.0.1.0.0-py3-none-any.whl"


def wheel() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        base = "odoo/addons/web_responsive/"
        zf.writestr(base + "__manifest__.py", repr({"name": "Web", "version": "19.0.1.0.0"}))
        zf.writestr(base + "__init__.py", "")
    return buf.getvalue()


class EmptyDatabases(FakeRunner):
    def query(self, job_dir, db, sql, limit=50, timeout_ms=60_000):
        self.calls.append(("query", db))
        return super().query(job_dir, db, sql, limit, timeout_ms)


def test_upload_to_done_with_the_real_modules(tmp_path, monkeypatch):
    data = wheel()

    def pypi(module):
        return ["18.0.1.0.0", "19.0.1.0.0"] if module == "web_responsive" else []

    def http_get(url, limit):
        if url.startswith("https://pypi.org/pypi/odoo-addon-web-responsive/19.0.1.0.0/json"):
            digest = hashlib.sha256(data).hexdigest()
            urls = [
                {
                    "packagetype": "bdist_wheel",
                    "filename": WHEEL_URL.rsplit("/", 1)[1],
                    "url": WHEEL_URL,
                    "digests": {"sha256": digest},
                }
            ]
            return json.dumps({"urls": urls}).encode()
        assert url == WHEEL_URL
        return data

    monkeypatch.setattr(modules, "pypi_releases", pypi)
    monkeypatch.setattr(oca, "http_get", http_get)

    p = Pipeline(JobStore(tmp_path / "jobs"), EmptyDatabases())
    manifest = {
        "modules": {
            "base": "16.0.1.3",
            "account": "16.0.1.2",
            "sale": "16.0.1.2",
            "web_responsive": "16.0.1.0.0",
            "x_custom_quote": "16.0.1.0",
            "x_theme": "16.0.1.0",
        }
    }
    job = p.upload("acme.zip", backup_zip(**manifest))
    job = p.set_target(job.id, "19.0")
    kinds = {a.module: (a.kind, a.state) for a in job.apps}
    assert kinds == {
        "web_responsive": ("oca", "found"),
        "x_custom_quote": ("other", "needs_code"),
        "x_theme": ("other", "needs_code"),
    }
    p.add_code(job.id, "x_custom_quote", zip_data=module_zip("x_custom_quote"))
    assert p.add_code(job.id, "x_theme", leave_out=True).state == "ready"
    p.start(job.id, "19.0")
    job = p.wait(job.id)
    assert job.state == "done", job.error
    assert [c["n"] for c in job.report["checks"]] == [1, 2, 3, 4, 5, 6, 7, 8, 13, 9, 14, 10]
    code = p.job_dir(job.id) / "code"
    assert (code / "web_responsive" / "web_responsive" / "__manifest__.py").is_file()
    assert (code / "x_custom_quote" / "x_custom_quote" / "__manifest__.py").is_file()
    assert any(c[0] == "query" for c in p.runner.calls)
