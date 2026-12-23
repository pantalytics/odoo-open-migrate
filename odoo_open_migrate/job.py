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

import json
import secrets
import stat
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .recipe import Recipe

FINISHED = ("done", "needs_review")  # the results are here
STATES = ("uploaded", "needs_code", "ready", "running", "needs_fix", *FINISHED, "failed", "gave_up")
APP_STATES = ("needs_code", "found", "left_out")
MAX_FIXES_PER_HOP = 5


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


class JobStore:
    """Jobs as folders under `root`. One process owns a store."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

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
        tmp = folder / "job.json.tmp"
        tmp.write_text(json.dumps(job.to_dict(), indent=1))
        tmp.replace(folder / "job.json")
        return job

    def get(self, job_id: str) -> Job:
        path = self.folder(job_id) / "job.json"
        if not path.exists():
            raise NoJob(job_id)
        return Job.from_dict(json.loads(path.read_text()))

    def recipe(self, job_id: str) -> Recipe:
        return Recipe.load(self.folder(job_id) / "recipe.json")

    def save_recipe(self, job_id: str, recipe: Recipe) -> None:
        recipe.save(self.folder(job_id) / "recipe.json")

    def all(self, owner: str | None = None) -> list[Job]:
        """Every job, newest first; with `owner`, only that person's."""
        jobs = [Job.from_dict(json.loads(p.read_text())) for p in self.root.glob("*/job.json")]
        if owner is not None:
            jobs = [j for j in jobs if j.owner == owner]
        return sorted(jobs, key=lambda j: j.created_at, reverse=True)
