"""A disk that is full to the last byte: a job never stays `running`, and once there is room
it can be removed and tried again (job.JobStore, runsteps._fail)."""

import errno
import shutil
from pathlib import Path

import pytest
from engine_fakes import Agent, backup_zip, install, module_zip

from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.fake import FakeRunner


class Disk:
    """Writes of a job's files fail while `full`; `room`: they fit once `.room` is gone."""

    def __init__(self, monkeypatch, root):
        self.full, self.room = False, False
        write = Path.write_text

        def write_text(path, text, *args, **kwargs):
            kept = (root / ".room").exists()
            ours = path.name.startswith(("job.json", "recipe.json"))
            if self.full and ours and (kept or not self.room):
                raise OSError(errno.ENOSPC, "No space left on device")
            return write(path, text, *args, **kwargs)

        usage = shutil.disk_usage

        def disk_usage(path):
            return usage(path)._replace(free=0) if self.full else usage(path)

        monkeypatch.setattr(Path, "write_text", write_text)
        monkeypatch.setattr(shutil, "disk_usage", disk_usage)


class Full(FakeRunner):
    """The disk fills up during the second hop (or while the result is written)."""

    def __init__(self, disk, at):
        super().__init__()
        self.disk, self.at = disk, at

    def hop(self, job_dir, hop, *args):
        if self.at == hop[0] and self.disk is not None:
            self.fill()
        return super().hop(job_dir, hop, *args)

    def copies(self, job_dir, live_zip, *args):
        if self.at == "finish" and self.disk is not None:
            live_zip.with_name(live_zip.name + ".tmp").write_bytes(b"half a zip")
            self.fill()
        return super().copies(job_dir, live_zip, *args)

    def fill(self):
        self.disk.full = True
        self.disk = None  # once
        raise RunError("no_disk", "The disk of the worker is full.")


@pytest.fixture
def full(tmp_path, monkeypatch):
    install(monkeypatch)
    root = tmp_path / "jobs"

    def make(at, room=False):
        disk = Disk(monkeypatch, root)
        disk.room = room
        p = Pipeline(JobStore(root), Full(disk, at), Agent())
        job = p.upload("a.zip", backup_zip())
        p.set_target(job.id, "19.0")
        for name in ("x_custom_quote", "x_theme"):
            p.add_code(job.id, name, zip_data=module_zip(name))
        p.start(job.id)
        assert p.wait(job.id).state != "running"
        return p, disk, job.id

    return make


@pytest.mark.parametrize("at", ["16.0", "17.0", "finish"])
def test_a_job_whose_end_cannot_be_saved_has_failed_all_the_same(full, at):
    p, _disk, jid = full(at)
    job = p.view(jid)
    assert (job["state"], job["error"]["reason"], job["retryable"]) == ("failed", "no_disk", True)
    assert [j.state for j in p.store.all()] == ["failed"]
    assert not list(p.job_dir(jid).glob("*.tmp"))
    p.delete(jid)
    assert not p.job_dir(jid).exists() and p.store.all() == []


@pytest.mark.parametrize("at", ["16.0", "17.0", "finish"])
def test_it_runs_to_the_end_once_there_is_room(full, at):
    p, disk, jid = full(at)
    with pytest.raises(PipelineError) as err:
        p.retry(jid)
    assert (err.value.reason, err.value.status) == ("no_disk", 507)
    assert p.view(jid)["state"] == "failed"  # still, and still to be tried again
    disk.full = False
    if p.retry(jid).state == "ready":
        p.start(jid)
    assert p.wait(jid).state == "done"


def test_the_room_kept_aside_is_what_the_end_is_written_in(full, tmp_path):
    p, disk, jid = full("17.0", room=True)
    assert not (tmp_path / "jobs" / ".room").exists()
    assert JobStore(p.store.root).get(jid).state == "failed"  # on disk, not only here
    disk.full = False
    p.retry(jid)
    p.wait(jid)
    assert (tmp_path / "jobs" / ".room").exists()  # kept aside again


def test_what_was_held_is_written_when_there_is_room_again(full):
    p, disk, jid = full("17.0")
    assert JobStore(p.store.root).get(jid).state == "running"  # what the disk still says
    disk.full = False
    p.expire()  # the hourly round
    assert JobStore(p.store.root).get(jid).state == "failed"
