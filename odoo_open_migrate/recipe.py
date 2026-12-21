"""The job's recipe: every fix that a hop needs beyond OpenUpgrade.

A fix belongs to one hop and runs before or after OpenUpgrade on that hop.
It is proposed (by the agent or a person) and runs only once approved, and
only on the next run, on a copy. A production run replays the approved fixes
of a passed test run and nothing else.

Kinds:
- `sql`: SQL run in one transaction on the copy (`body` is the SQL).
- `uninstall`: mark a module uninstalled before the hop (`body` is the name).
- `rename`: a module renamed upstream (`body` is "old new").
"""

import json
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

KINDS = ("sql", "uninstall", "rename")
WHEN = ("pre", "post")


class BadFix(ValueError):
    """A fix that cannot be added. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


@dataclass
class Fix:
    hop: str  # "17.0 to 18.0"
    when: str  # pre | post
    kind: str  # sql | uninstall | rename
    body: str
    why: str  # one sentence, for people
    by: str = "agent"  # agent | person
    approved: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def validate(self) -> None:
        if self.when not in WHEN:
            raise BadFix("bad_when", f"when must be one of {', '.join(WHEN)}")
        if self.kind not in KINDS:
            raise BadFix("bad_kind", f"kind must be one of {', '.join(KINDS)}")
        if not self.body.strip():
            raise BadFix("empty_body", "a fix needs a body")
        if self.kind == "rename" and len(self.body.split()) != 2:
            raise BadFix("bad_rename", "a rename is two module names: old new")
        if not self.why.strip():
            raise BadFix("no_why", "say in one sentence why the fix is needed")


@dataclass
class Recipe:
    fixes: list[Fix] = field(default_factory=list)

    def propose(self, fix: Fix) -> Fix:
        fix.validate()
        fix.approved = False
        self.fixes.append(fix)
        return fix

    def approve(self, fix_id: str) -> Fix:
        fix = self.get(fix_id)
        fix.approved = True
        return fix

    def reject(self, fix_id: str) -> None:
        self.fixes.remove(self.get(fix_id))

    def get(self, fix_id: str) -> Fix:
        for fix in self.fixes:
            if fix.id == fix_id:
                return fix
        raise BadFix("no_such_fix", f"no fix {fix_id} in this recipe")

    def pending(self) -> list[Fix]:
        return [f for f in self.fixes if not f.approved]

    def for_hop(self, hop: str, when: str) -> list[Fix]:
        """The approved fixes that run on `hop` at `when`, in the order they were added."""
        return [f for f in self.fixes if f.approved and f.hop == hop and f.when == when]

    def to_dict(self) -> dict:
        return {"fixes": [asdict(f) for f in self.fixes]}

    @classmethod
    def from_dict(cls, data: dict) -> "Recipe":
        return cls([Fix(**f) for f in data.get("fixes", [])])

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=1))

    @classmethod
    def load(cls, path: Path) -> "Recipe":
        return cls.from_dict(json.loads(path.read_text())) if path.exists() else cls()
