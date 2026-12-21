import io
import tarfile
import zipfile

import pytest

from odoo_open_migrate.runner import RunError, streams


def test_filestore_round_trip(tmp_path):
    src = tmp_path / "in.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("dump.sql", "--")
        zf.writestr("manifest.json", "{}")
        zf.writestr("filestore/ab/ab12", b"one")
        zf.writestr("filestore/cd/cd34", b"two")
    buf = io.BytesIO()
    with zipfile.ZipFile(src) as zf:
        streams.tar_filestore(zf, buf)
    buf.seek(0)
    with tarfile.open(fileobj=buf) as tar:
        assert sorted(tar.getnames()) == ["ab", "ab/ab12", "cd", "cd/cd34"]
    # `docker cp <db>:<filestore>/work -` puts the folder's name in front.
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, body in (("work/ab/ab12", b"one"), ("work/cd/cd34", b"two")):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        folder = tarfile.TarInfo("work/ab")
        folder.type = tarfile.DIRTYPE
        tar.addfile(folder)
    out.seek(0)
    dest = tmp_path / "out.zip"
    with zipfile.ZipFile(dest, "w") as zf:
        assert streams.untar_filestore(out, zf) == 2
    with zipfile.ZipFile(dest) as zf:
        assert zf.read("filestore/ab/ab12") == b"one"
        assert sorted(zf.namelist()) == ["filestore/ab/ab12", "filestore/cd/cd34"]


def test_filestore_path_that_leaves_is_refused(tmp_path):
    src = tmp_path / "in.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("filestore/../../etc/x", b"no")
    with zipfile.ZipFile(src) as zf, pytest.raises(RunError) as err:
        streams.tar_filestore(zf, io.BytesIO())
    assert err.value.reason == "restore_failed"
