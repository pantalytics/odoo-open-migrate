"""The upload: a backup zip in, read, a job made; and a job removed again.

A person has at most `MAX_OPEN_JOBS` jobs that are not done or failed, so
one account cannot fill the worker's disk; a job they no longer want goes
with `delete`, which also removes what the runner left for it.
"""

import io
import shutil
from pathlib import Path
from typing import BinaryIO

from . import backup as backup_mod
from . import enterprise
from . import hops as hops_mod
from .backup_dump import read_licences
from .job import Error, Job, PipelineError
from .modules import community_modules
from .runner import RunError
from .stops import refusal

MAX_BACKUP_BYTES = 10 * 1024**3  # plan section 4: a zip up to 10 GiB, for both doors
CHUNK = 1 << 20
TOO_BIG = "The backup is larger than 10 GiB, the most we take."
NO_DISK = "The worker has too little free disk for this backup. Try again later."
# The disk a run needs, as a multiple of the zip: the zip, ref, work and a snapshot per hop.
DISK_FACTOR = 3
MAX_OPEN_JOBS = 3
CLOSED = ("done", "failed")
TOO_MANY = (
    "You have {n} upgrades that are not finished. Remove one under Recent upgrades, "
    "or let one finish, then upload again."
)


def too_big() -> PipelineError:
    return PipelineError("too_big", TOO_BIG, 413)


class UploadSteps:
    """Pipeline's upload and remove steps (a mixin: the store, locks and runner are Pipeline's)."""

    max_open_jobs = MAX_OPEN_JOBS

    def disk_free(self) -> int:
        return shutil.disk_usage(self.store.root).free

    def _disk(self, need: int) -> None:
        if self.disk_free() < need:
            raise PipelineError("no_disk", NO_DISK, 507)

    @staticmethod
    def _agent_busy(job: Job) -> bool:
        agent = job.report.get("agent")
        return isinstance(agent, dict) and bool(agent.get("busy") or agent.get("chatting"))

    def upload(self, filename: str, data: bytes | BinaryIO, owner: str = "local") -> Job:
        """Keep the zip and read it. A refused zip leaves no job folder behind."""
        size = None
        if isinstance(data, bytes | bytearray):
            size = len(data)
            if size > MAX_BACKUP_BYTES:
                raise too_big()
            data = io.BytesIO(data)
        job_id, zip_path = self.begin_upload(size, owner)
        try:
            written = 0
            with zip_path.open("wb") as out:
                while chunk := data.read(CHUNK):
                    written += len(chunk)
                    if written > MAX_BACKUP_BYTES:
                        raise too_big()
                    out.write(chunk)
        except BaseException:
            self.drop_upload(job_id)
            raise
        return self.finish_upload(job_id, filename, owner, check_disk=size is None)

    def begin_upload(self, size: int | None = None, owner: str = "local") -> tuple[str, Path]:
        """A new job folder and where its zip goes. `size`, when known, is checked first.

        `owner` may have at most `MAX_OPEN_JOBS` jobs that are not done or
        failed, counting the uploads still coming in (`too_many_jobs`).
        """
        if size is not None:
            self._room_for(size)
        with self._locks_guard:
            self._open_jobs(owner)
            job_id = self.store.new_id()
            folder = self.job_dir(job_id)
            folder.mkdir(parents=True)
            self._uploading[job_id] = owner
        return job_id, folder / "backup.zip"

    def check_upload(self, owner: str = "local", size: int | None = None) -> None:
        """What `begin_upload` would refuse now (`too_big`, `no_disk`, `too_many_jobs`),
        without making anything: for a door that asks before the bytes are sent."""
        if size is not None:
            self._room_for(size)
        with self._locks_guard:
            self._open_jobs(owner)

    def _room_for(self, size: int) -> None:
        if size > MAX_BACKUP_BYTES:
            raise too_big()
        self._disk(size * (DISK_FACTOR + hops_mod.NEWEST - hops_mod.OLDEST))

    def _open_jobs(self, owner: str) -> None:
        """`too_many_jobs` when `owner` is at the cap; call it holding `_locks_guard`."""
        busy = sum(1 for o in self._uploading.values() if o == owner)
        busy += sum(1 for j in self.store.all(owner) if j.state not in CLOSED)
        if busy >= self.max_open_jobs:
            raise PipelineError("too_many_jobs", TOO_MANY.format(n=self.max_open_jobs), 409)

    def drop_upload(self, job_id: str) -> None:
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)
        with self._locks_guard:
            self._uploading.pop(job_id, None)

    def finish_upload(
        self, job_id: str, filename: str, owner: str = "local", *, check_disk: bool = False
    ) -> Job:
        """Read the zip written by `begin_upload`'s caller; refused, the folder goes."""
        zip_path = self.job_dir(job_id) / "backup.zip"
        name = Path(filename or "").name
        try:
            size = zip_path.stat().st_size
            if size == 0:
                raise PipelineError("empty_file", f"{backup_mod.the_file(name)} is empty", 422)
            if check_disk:
                self._disk(size * (DISK_FACTOR - 1 + hops_mod.NEWEST - hops_mod.OLDEST))
            try:
                b = backup_mod.read(zip_path, name or None)
                stop = refusal(b)
                found = None if stop else self._enterprise(b, zip_path)
            except backup_mod.Refused as exc:
                raise PipelineError(exc.reason, exc.detail, 422) from None
        except BaseException:
            self.drop_upload(job_id)
            raise
        job = Job(
            id=job_id,
            filename=name or "backup.zip",
            source=b.series,
            edition=b.edition,
            modules=len(b.modules),
            owner=owner,
        )
        if found:
            job.report["enterprise"] = enterprise.as_report(found)
        if not stop:
            self._queue_check(job)  # dump.sql through the filter, in the background
        if stop:
            job.state = "failed"
            job.error = Error(*stop)
            # A job that stops at the upload never runs: its zip holds no disk.
            zip_path.unlink(missing_ok=True)
        self.store.save(job)
        with self._locks_guard:
            self._uploading.pop(job_id, None)
        if not stop:
            self._spawn_check(job_id)
        return job

    @staticmethod
    def _enterprise(b: backup_mod.Backup, zip_path: Path) -> enterprise.Found | None:
        """Which modules of an Enterprise backup are Enterprise's, read from its dump."""
        if b.edition != backup_mod.ENTERPRISE:
            return None
        installed = read_licences(zip_path)
        return enterprise.find(installed, community_modules(f"{b.major}.0"))

    # -- remove ------------------------------------------------------------

    def delete(self, job_id: str) -> None:
        """The job and everything it left, gone; not while it runs (`wrong_state`)."""
        with self.lock(job_id):
            job = self.store.get(job_id)
            if job.state == "running":
                raise PipelineError(
                    "wrong_state", "the job is running; remove it once it has stopped"
                )
            if self._agent_busy(job):
                raise PipelineError("ai_busy", "the AI is working on this job; try again shortly")
            self._remove(job_id)
        with self._locks_guard:
            self._locks.pop(job_id, None)

    def _remove(self, job_id: str) -> None:
        """Containers and volumes, then the folder; call it holding the job's lock."""
        try:
            self.runner.cleanup(self.job_dir(job_id))
        except RunError as exc:
            raise PipelineError(exc.reason, exc.detail, 503) from None
        shutil.rmtree(self.job_dir(job_id))
