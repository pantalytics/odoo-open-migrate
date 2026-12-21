import json
import zipfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def make_zip(tmp_path):
    """Build a backup zip shaped like Odoo's: dump.sql, filestore/, manifest.json."""

    def make(manifest="community_16_covered.json", *, dump=True, filestore=True, raw=None):
        path = tmp_path / "backup.zip"
        with zipfile.ZipFile(path, "w") as zf:
            if manifest is not None:
                body = raw if raw is not None else (FIXTURES / manifest).read_text()
                zf.writestr("manifest.json", body)
            if dump:
                zf.writestr("dump.sql", "-- demo\n")
            if filestore:
                zf.writestr("filestore/ab/ab12", b"x")
        return path

    return make


@pytest.fixture
def manifest():
    def load(name):
        return json.loads((FIXTURES / name).read_text())

    return load
