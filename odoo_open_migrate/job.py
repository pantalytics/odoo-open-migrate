"""A job: one backup on its way to a target version, and where it stands.

The job is a folder on the worker's disk and nothing else:

    <jobs>/<id>/job.json       this state
    <jobs>/<id>/backup.zip     the zip as uploaded, never changed
    <jobs>/<id>/recipe.json    the fixes (recipe.py)
    <jobs>/<id>/code/<module>  new code the customer pointed to, per app
    <jobs>/<id>/logs/<hop>.log each hop's log
    <jobs>/<id>/result-test.zip, result-live.zip   the upgraded backup, once done
    <jobs>/<id>/.upload-*.zip  an app's zip on its way in, removed once read

States, in the order a job moves through them (the tool shows one screen per
state; see docs/plan.md 3.4):

- `uploaded`: the zip is here and read; the person picks the target.
- `needs_code`: apps not from Odoo or OCA wait for their new code.
- `ready`: every app has its code or is left out; the run can start.
- `running`: a hop is running (`hop` says which).
- `needs_fix`: a hop failed; `error` says where, the agent may propose a fix.
- `done`: the results and the report are here.
- `needs_review`: the same, and a quality check failed (resultsteps.py).
- `failed`: refused or broken in a way no fix can help (`error.reason`).
- `gave_up`: the tries per hop are spent; a person takes over.
"""

import contextlib
import copy
import errno
import json
import logging
import secrets
import shutil
import stat
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .recipe import Recipe

FINISHED = ("done", "needs_review")  # the results are here
STATES = ("uploaded", "needs_code", "ready", "running", "needs_fix", *FINISHED, "failed", "gave_up")
APP_STATES = ("needs_code", "found", "left_out")
MAX_FIXES_PER_HOP = 5
FULL = (errno.ENOSPC, errno.EDQUOT)  # what a disk without room answers
ROOM = 4 << 20  # bytes kept aside in a store for the day there is none; a job is a few KB

log = logging.getLogger(__name__)


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def is_file(path: Path) -> bool:
    """A regular file and not a link to one: the only thing served from a job's folder."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


@dataclass
class App:
    """A module that is not Odoo's own: where its target-version code comes from."""

    module: str
    kind: str  # oca | theme (Odoo's own, themes.py) | other
    state: str = "needs_code"  # needs_code | found | left_out
    source: str = (
        ""  # "oca", "zip", or a GitHub URL with branch or commit: https://github.com/o/r@19.0
    )
    version: str = ""  # the version its manifest says, once found
    detail: str = ""  # why it is not found yet, one sentence
    was: str = ""  # its name in the backup, when a hop renames it to `module`


@dataclass
class Error:
    reason: str  # fixed word
    detail: str  # one sentence
    hop: str = ""
    log_tail: str = ""  # the last lines of the hop's log, redacted


@dataclass
class Job:
    id: str
    filename: str
    source: str  # "16.0"
    edition: str  # community | enterprise
    modules: int
    owner: str = "local"  # the person's `sub` from the identity provider; "local" without one
    state: str = "uploaded"
    target: str = ""  # "19.0" once picked
    hops: list[str] = field(default_factory=list)  # ["16.0 to 17.0", ...]
    hop: str = ""  # the hop running or failed
    done_hops: list[str] = field(default_factory=list)
    apps: list[App] = field(default_factory=list)
    error: Error | None = None
    tries: dict[str, int] = field(default_factory=dict)  # fixes tried per hop
    report: dict = field(default_factory=dict)
    chat: list[dict] = field(default_factory=list)  # {"role": "ai"|"person", "text": ...}
    ai_cost_eur: float = 0.0
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)

    @property
    def step(self) -> tuple[int, int]:
        """(this hop's number, number of hops), for "Step 2 of 4"."""
        n = len(self.hops)
        return (min(len(self.done_hops) + 1, n), n)

    def result_name(self, mode: str) -> str:
        """What an upgraded zip is called when it leaves: `acme-odoo19-test.zip`, `-live`."""
        return f"{Path(self.filename).stem}-odoo{self.target.split('.')[0]}-{mode}.zip"

    @property
    def left_behind_name(self) -> str:
        return f"{Path(self.filename).stem}-not-in-odoo{self.target.split('.')[0]}.zip"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["step"] = list(self.step)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        # `mode` is what a job had before the choice moved to its end.
        data = {k: v for k, v in data.items() if k not in ("step", "mode")}
        data["apps"] = [App(**a) for a in data.get("apps", [])]
        data["error"] = Error(**data["error"]) if data.get("error") else None
        return cls(**data)


class PipelineError(Exception):
    """A call the job cannot take. `reason` is a fixed word, `status` an HTTP code."""

    def __init__(self, reason: str, detail: str, status: int = 409):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.status = status


class NoJob(KeyError):
    pass


NO_ROOM = PipelineError(
    "no_disk", "The disk of the worker is full, so this could not be saved. Make room, then try "
    "again.", 507,
)  # fmt: skip


class JobStore:
    """Jobs as folders under `root`. One process owns a store.

    A full disk must not leave a job `running` for ever because its end cannot be written. So
    `.room` keeps some space that a save takes when there is none left, and what still cannot be
    written of a job that ended is held here (`settle`) and written once there is room."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._held: dict[str, dict] = {}

    def _keep_room(self) -> None:
        room = self.root / ".room"
        with contextlib.suppress(OSError):
            if not room.exists() and shutil.disk_usage(self.root).free > 16 * ROOM:
                room.write_bytes(b"\0" * ROOM)

    def _write(self, path: Path, text: str) -> None:
        """In one go, or not at all (`no_disk`). Without space it takes `.room`'s."""
        tmp = path.with_name(path.name + ".tmp")
        for last in (False, True):
            try:
                tmp.write_text(text)
                tmp.replace(path)
                break
            except OSError as exc:
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)
                    (self.root / ".room").unlink(missing_ok=True)
                if exc.errno not in FULL:
                    raise
                if last:
                    raise NO_ROOM from None

    def new_id(self) -> str:
        return secrets.token_hex(6)

    def folder(self, job_id: str) -> Path:
        if not job_id.isalnum():
            raise NoJob(job_id)
        return self.root / job_id

    def save(self, job: Job) -> Job:
        job.updated_at = now()
        folder = self.folder(job.id)
        folder.mkdir(parents=True, exist_ok=True)
        self._write(folder / "job.json", json.dumps(job.to_dict(), indent=1))
        self._held.pop(job.id, None)
        self._keep_room()
        return job

    def settle(self, job: Job) -> Job:
        """`save` for the end of something (a run, a check, the AI's turn), which must be known
        whatever the disk says: without room it is held and `flush` writes it later."""
        try:
            return self.save(job)
        except PipelineError:
            log.error("job %s: no disk space for its state; held until there is", job.id)
            self._held[job.id] = job.to_dict()
            return job

    def flush(self) -> None:
        """Write what `settle` held, as far as there is room by now."""
        for data in list(self._held.values()):
            with contextlib.suppress(PipelineError):
                self.save(Job.from_dict(data))

    def forget(self, job_id: str) -> None:
        self._held.pop(job_id, None)

    def get(self, job_id: str) -> Job:
        if held := self._held.get(job_id):
            return Job.from_dict(copy.deepcopy(held))
        path = self.folder(job_id) / "job.json"
        if not path.exists():
            raise NoJob(job_id)
        return Job.from_dict(json.loads(path.read_text()))

    def recipe(self, job_id: str) -> Recipe:
        return Recipe.load(self.folder(job_id) / "recipe.json")

    def save_recipe(self, job_id: str, recipe: Recipe) -> None:
        self._write(self.folder(job_id) / "recipe.json", recipe.dumps())

    def all(self, owner: str | None = None) -> list[Job]:
        """Every job, newest first; with `owner`, only that person's."""
        jobs = [self.get(p.parent.name) for p in self.root.glob("*/job.json")]
        if owner is not None:
            jobs = [j for j in jobs if j.owner == owner]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)
