import errno
import io
import subprocess
import sys
import tarfile
import zipfile

import pytest

from odoo_open_migrate.runner import RunError, streams

ZIP = "oom_left_behind.zip"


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


def _tar(*names):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
    out.seek(0)
    return out


@pytest.mark.parametrize("name", ["work/../x", "work/./x", "/work/x", "work//x", ".."])
def test_untar_refuses_a_path_that_leaves(tmp_path, name):
    with zipfile.ZipFile(tmp_path / "out.zip", "w") as zf, pytest.raises(RunError) as err:
        streams.untar_filestore(_tar("work/ok", name), zf)
    assert err.value.reason == "pack_failed"


def test_pipe_in_past_its_deadline_is_killed(tmp_path):
    log = tmp_path / "x.log"
    with log.open("w") as fh, pytest.raises(RunError) as err:
        streams.pipe_in(["sleep", "30"], io.BytesIO(b""), fh, log, "restore_failed", 0.5)
    assert err.value.reason == "restore_failed" and "did not finish within" in err.value.detail


def test_dump_into_past_its_deadline_is_killed(tmp_path):
    out, log = tmp_path / "out.zip", tmp_path / "x.log"
    with zipfile.ZipFile(out, "w") as zf, log.open("w") as fh, pytest.raises(RunError) as err:
        streams.dump_into(["sleep", "30"], zf, "dump.sql", fh, 0.5)
    assert err.value.reason == "pack_failed" and "did not finish" in err.value.detail


def test_a_broken_stream_is_named_and_the_process_killed(tmp_path):
    proc = subprocess.Popen(["sleep", "30"])
    with pytest.raises(RunError) as err, streams.bounded(proc, 60, "pack_failed", "the filestore"):
        streams.untar_filestore(io.BytesIO(b"not a tar at all" * 100), None)
    assert err.value.reason == "pack_failed" and "broke off (ReadError)" in err.value.detail
    assert proc.poll() is not None


def test_a_full_disk_is_named(tmp_path):
    proc = subprocess.Popen(["sleep", "30"])
    with pytest.raises(RunError) as err, streams.bounded(proc, 60, "pack_failed", "dump.sql"):
        raise OSError(errno.ENOSPC, "No space left on device")
    assert err.value.reason == "no_disk"


def test_pipe_in_reports_the_command_that_failed(tmp_path):
    log = tmp_path / "x.log"
    with log.open("w") as fh, pytest.raises(RunError) as err:
        streams.pipe_in(["sh", "-c", "echo nope; exit 3"], io.BytesIO(b""), fh, log, "x", 30)
    assert err.value.reason == "x" and "nope" in err.value.detail


def _member(name, kind=tarfile.REGTYPE, body=b"", link=""):
    info = tarfile.TarInfo(name)
    info.type, info.size, info.linkname = kind, len(body), link
    return info, body


def _out(tmp_path, *members, limit=100, code=0):
    """`one_file_out` on a stand-in for `docker cp <db>:<path> -` that answers `members`."""
    with tarfile.open(tmp_path / "said.tar", "w") as tar:
        for info, body in members:
            tar.addfile(info, io.BytesIO(body))
    said = "import shutil, sys; shutil.copyfileobj(open(sys.argv[1], 'rb'), sys.stdout.buffer); "
    said += f"sys.stdout.flush(); sys.exit({code})"
    cmd = [sys.executable, "-c", said, str(tmp_path / "said.tar")]
    dest = tmp_path / "left_behind.zip"
    streams.one_file_out(cmd, ZIP, dest, limit, 30, "left_behind_refused")
    return dest


def test_one_file_comes_out_as_a_file(tmp_path):
    assert _out(tmp_path, _member(ZIP, body=b"PK")).read_bytes() == b"PK"


@pytest.mark.parametrize(
    "members",
    [
        [_member(ZIP, tarfile.SYMTYPE, link="/etc/passwd")],
        [_member(ZIP, tarfile.LNKTYPE, link="/etc/passwd")],
        [_member(ZIP, tarfile.DIRTYPE)],
        [_member(ZIP, tarfile.FIFOTYPE)],
        [_member(ZIP, body=b"PK"), _member(ZIP, body=b"PK")],
        [_member(ZIP, body=b"PK"), _member("more", body=b"x")],
        [_member("../" + ZIP, body=b"PK")],
        [_member(ZIP, body=b"x" * 101)],
    ],
    ids=["symlink", "hard link", "folder", "pipe", "twice", "extra member", "name", "too large"],
)
def test_anything_but_one_regular_file_is_refused(tmp_path, members):
    with pytest.raises(RunError) as err:
        _out(tmp_path, *members)
    assert err.value.reason == "left_behind_refused"
    assert [p.name for p in tmp_path.iterdir()] == ["said.tar"]  # nothing written, no .tmp


def test_a_link_that_waits_where_the_copy_goes_is_not_followed(tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("mine")
    (tmp_path / "left_behind.zip.tmp").symlink_to(victim)
    (tmp_path / "left_behind.zip").symlink_to(victim)
    dest = _out(tmp_path, _member(ZIP, body=b"PK"))
    assert victim.read_text() == "mine"
    assert not dest.is_symlink() and dest.read_bytes() == b"PK"


def test_a_copy_that_fails_can_be_tried_again(tmp_path):
    for members, code in (([], 1), ([], 0), ([_member(ZIP, body=b"PK")], 1)):
        with pytest.raises(RunError) as err:
            _out(tmp_path, *members, code=code)
        assert err.value.reason == "docker_failed"
        assert not (tmp_path / "left_behind.zip").exists()
