"""The job's recipe: every fix that a hop needs beyond OpenUpgrade.

A fix belongs to one hop and runs before or after OpenUpgrade on that hop.
It is proposed (by the agent or a person) and runs only once approved, and
only on the next run, on a copy. A production run replays the approved fixes
of a passed test run and nothing else.

Kinds:
- `sql`: SQL run in one transaction on the copy (`body` is the SQL).
- `uninstall`: mark a module uninstalled before the hop (`body` is the name).
- `rename`: a module renamed upstream (`body` is "old new").
- `skip`: one of our own standard steps on this hop is not run for this job
  (`body` is its name in deviations/). With an `sql` fix beside it, that is how
  a job does it another way.

`validate` refuses what a person should never be asked to approve: a module
name that is not one, and in an `sql` body a psql meta-command (a backslash
outside a literal), server programs and files (`COPY ... PROGRAM`, `COPY` to
or from a file, `lo_import`/`lo_export`, `pg_read_file` and its kin),
`ALTER SYSTEM`, `CREATE EXTENSION`, `dblink` and a lone carriage return, each `bad_sql`. The body
runs as the database's owner, so this is a text check in front of the real
wall, which is the person who reads the fix and says yes. Words inside
string literals count too: a DO block can EXECUTE them. For the same reason a
fix holds no character that a screen does not show, or shows in another order
than it runs (`hidden_text`, in `why` as well).
"""

import json
import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import deviations, sqltext

KINDS = ("sql", "uninstall", "rename", "skip")
WHEN = ("pre", "post")
MAX_BODY = 100_000  # bytes; the body is one argument of `psql -c`
MODULE = re.compile(r"^[a-z0-9_]+$")

_FORBIDDEN = [
    (re.compile(p, re.I | re.S), what)
    for p, what in (
        (r"\b(?:TO|FROM)\s+PROGRAM\b", "COPY ... PROGRAM runs a program on the server"),
        (r"\bCOPY\b[^;]*?\b(?:TO|FROM)\s+(?:E?'|\$)", "COPY to or from a file"),
        (r"\bALTER\s+SYSTEM\b", "ALTER SYSTEM changes the server"),
        (r"\bCREATE\s+(?:OR\s+REPLACE\s+)?EXTENSION\b", "CREATE EXTENSION"),
        (r"\blo_(?:import|export)\b", "lo_import and lo_export read and write server files"),
        (r"\bpg_(?:read_file|read_binary_file|ls_dir|stat_file|file_write)\b", "server files"),
        (r"\bdblink", "dblink reaches another database"),
    )
]


class BadModuleName(ValueError):
    pass


def module_name(name: str) -> str:
    """`name` stripped, or BadModuleName: Odoo's module names are [a-z0-9_]."""
    name = name.strip()
    if not MODULE.match(name):
        raise BadModuleName(f"{name!r} is not a module name")
    return name


def sql_problem(body: str) -> str:
    """Why an `sql` body is refused, or "" when it may be shown to a person."""
    if "\r" in body.replace("\r\n", "\n"):
        # PostgreSQL ends a line comment at a lone carriage return; a screen does not.
        return "a carriage return without a newline hides a line from the person who reads it"
    try:
        parts = sqltext.split(body)
    except sqltext.Unclosed as exc:
        return str(exc)
    if sqltext.has_backslash(parts):
        return "a backslash outside a quoted string is a psql command, not SQL"
    text = "".join(" " if kind == sqltext.COMMENT else part for kind, part in parts)
    for pattern, what in _FORBIDDEN:
        if pattern.search(text):
            return f"{what}: not allowed in a fix"
    return ""


# Letters and symbols that a font draws as nothing (Hangul fillers, the empty braille cell),
# and the variation selectors. What Unicode itself calls invisible goes by category.
_BLANK = set("\u115f\u1160\u3164\uffa0\u2800\u034f\u17b4\u17b5")
_BLANK |= {chr(c) for c in (*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0))}
_UNSEEN = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs")


def hidden_text(text: str) -> str:
    """The first character a person cannot see for what it is, as `U+202E (name)`, or ""."""
    for c in text.replace("\r\n", "\n"):
        if c in " \n\t" or (c not in _BLANK and unicodedata.category(c) not in _UNSEEN):
            continue
        return f"U+{ord(c):04X} ({unicodedata.name(c, 'no name').lower()})"
    return ""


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
    kind: str  # sql | uninstall | rename | skip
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
        if len(self.body.encode()) > MAX_BODY:
            raise BadFix("body_too_long", f"a fix body is at most {MAX_BODY} bytes")
        if self.kind == "rename" and len(self.body.split()) != 2:
            raise BadFix("bad_rename", "a rename is two module names: old new")
        if self.kind in ("rename", "uninstall"):
            try:
                for name in self.body.split() if self.kind == "rename" else [self.body]:
                    module_name(name)
            except BadModuleName as exc:
                raise BadFix("bad_module", str(exc)) from None
        if self.kind == "skip" and self.body.strip() not in deviations.names(self.hop):
            known = ", ".join(deviations.names(self.hop)) or "none"
            raise BadFix("bad_skip", f"a skip names one of our own steps on this hop: {known}")
        if self.kind == "sql" and (problem := sql_problem(self.body)):
            raise BadFix("bad_sql", problem)
        for text in (self.body, self.why):
            if what := hidden_text(text):
                raise BadFix(
                    "hidden_text",
                    f"{what} does not show on a screen, so nobody can see what the fix does; "
                    "write it as chr(...) when the SQL needs it",
                )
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

    def skipped(self, hop: str) -> set[str]:
        """Our own steps this job leaves out on `hop`."""
        return {
            f.body.strip() for f in self.fixes if f.approved and f.hop == hop and f.kind == "skip"
        }

    def to_dict(self) -> dict:
        return {"fixes": [asdict(f) for f in self.fixes]}

    @classmethod
    def from_dict(cls, data: dict) -> "Recipe":
        return cls([Fix(**f) for f in data.get("fixes", [])])

    def save(self, path: Path) -> None:
        """In one go: a status request that reads meanwhile sees the old recipe or the new."""
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(self.dumps())
        tmp.replace(path)

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), indent=1)

    @classmethod
    def load(cls, path: Path) -> "Recipe":
        return cls.from_dict(json.loads(path.read_text())) if path.exists() else cls()
