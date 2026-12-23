"""The few log lines a person (or the agent) sees when a hop fails.

A hop's full log stays on the job's disk. What leaves it (the job's error,
the agent's prompt) is the part around the first error, with values taken
out: Odoo and PostgreSQL quote the data they choke on, and that data is the
customer's. A quoted word is kept only when it looks like a technical name
(lowercase snake_case or dotted: a model, a field, a table, a module), since
the error makes no sense without it. PostgreSQL's `Failing row contains
(...)` becomes `(?)`, and a `DETAIL:` keeps only `Key (columns)=(?)` and the
words after it.

Logs can be gigabytes: everything here reads a file as a stream, or from
its end backwards (`tail`), never whole.
"""

import os
import re
from collections import deque
from collections.abc import Iterable
from pathlib import Path

from .. import deviations

TAIL_LINES = 40
BEFORE = 5
BLOCK = 1 << 16
# While Enterprise is on, every start of Odoo says so: its code is never here.
_NO_CODE = re.compile(r" odoo\.modules\.loading: Some modules are not loaded, ")
STRIP_LOG = "enterprise-community.log"
SAME_LOG = "same-version.log"
STEP = "=== oom: "
TAKING_OUT = f"{STEP}Enterprise's screens and rights"
LEAVING_OUT = f"{STEP}pre fix "  # in SAME_LOG: before the load, without the apps' code
OWN_WARNING = tuple(f"WARNING:  {d.name}: " for d in deviations.ALL)

# An obsolete record Odoo wants to delete while something still refers to it: PostgreSQL
# refuses, OpenUpgrade says so and keeps the record. Nothing is lost.
# An older Odoo logs the statement bare, a newer one as b'...'.
_DELETE = re.compile(r"""bad query: (?:b?['"])?DELETE FROM "(\w+)" WHERE id IN \(([\d, ]+)\)""")
_KEPT = re.compile(r"Could not delete obsolete record with ids \[([\d, ]+)\] of model ([\w.]+):")
# A company without a chart of accounts (a branch, an empty demo company) has none to load.
_NO_CHART = re.compile(r" OpenUpgrade: chart template False unknown ")
# Advice to who wrote a script, which does its work all the same.
_ADVICE = re.compile(r" OpenUpgrade: map_values is called with the same value for source and old ")
# Two records become one (`merge_records`): a link the other had too cannot be there twice, and
# is left where it was, to go with the record.
_LINK = re.compile(r'bad query: (?:b?[\'"])?UPDATE "(\w+_rel)"')
_LINK_AGAIN = re.compile(r' OpenUpgrade: Error after \S+ running UPDATE "(\w+_rel)"')
_TWICE = re.compile(r'^ERROR: +duplicate key value violates unique constraint "(\w+_rel)_')
# An app whose code is for the target version waits here until the last hop.
_WAITING = re.compile(r" odoo\.modules\.loading: Some modules have inconsistent states, ")
_ERROR = re.compile(r"\b(ERROR|CRITICAL)\b|^Traceback ")
_QUOTED = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")
_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}(?:\.[a-z0-9_]{1,63}){0,8}$")
_FAILING_ROW = re.compile(r"Failing row contains \(.*\)")
_DETAIL = re.compile(r"(DETAIL:\s*)(.*)$")
_DETAIL_KEY = re.compile(
    r"^Key \((?P<cols>.*?)\)=\(.*\)(?P<rest> (?:already exists|is not present in table"
    r"|is still referenced from table|conflicts with existing key).*)$"
)
_KEY_VALUE = re.compile(r"\)=\((.*?)\)")  # Key (vat)=(NL123) outside a DETAIL


def _keep_names(match: re.Match) -> str:
    value = match.group(1) if match.group(1) is not None else match.group(2)
    if _NAME.match(value):
        return match.group(0)
    quote = match.group(0)[0]
    return f"{quote}?{quote}"


def _detail(match: re.Match) -> str:
    key = _DETAIL_KEY.match(match.group(2))
    if key:
        rest = _QUOTED.sub(_keep_names, key.group("rest"))
        return f"{match.group(1)}Key ({key.group('cols')})=(?){rest}"
    return f"{match.group(1)}?"


def redact(line: str) -> str:
    line = _FAILING_ROW.sub("Failing row contains (?)", line)
    detail = _DETAIL.search(line)
    if detail:
        head = line[: detail.start()]
        return _KEY_VALUE.sub(")=(?)", _QUOTED.sub(_keep_names, head)) + _detail(detail)
    line = _QUOTED.sub(_keep_names, line)
    return _KEY_VALUE.sub(")=(?)", line)


def _window(rows: Iterable[str], lines: int) -> list[str]:
    """The lines around the first error of `rows`, else the last `lines`; one pass."""
    before: deque[str] = deque(maxlen=max(lines, BEFORE))
    window: list[str] = []
    found = False
    for row in rows:
        if not found:
            if _ERROR.search(row):
                found = True
                window = list(before)[-BEFORE:] if BEFORE else []
                window.append(row)
            else:
                before.append(row)
        else:
            window.append(row)
        if found and len(window) >= lines:
            break
    if not found:
        window = list(before)[-lines:]
    return window[:lines]


def error_tail(text: str, lines: int = TAIL_LINES) -> str:
    """The lines around the first ERROR, CRITICAL or Traceback, redacted.

    Without any, the last `lines` lines: a process that died without saying
    why still left its last words.
    """
    return "\n".join(redact(row) for row in _window(text.splitlines(), lines))


def _file_rows(path: Path, offset: int = 0):
    with Path(path).open("rb") as fh:
        fh.seek(offset)
        for raw in fh:
            yield raw.decode(errors="replace").rstrip("\r\n")


def error_tail_file(path: Path, offset: int = 0, lines: int = TAIL_LINES) -> str:
    """`error_tail` of the file from byte `offset` on, read as a stream."""
    return "\n".join(redact(row) for row in _window(_file_rows(path, offset), lines))


def tail(path: Path, n: int = TAIL_LINES) -> list[str]:
    """The last `n` lines of a file, read backwards in blocks (not redacted)."""
    if n <= 0:
        return []
    with Path(path).open("rb") as fh:
        end = fh.seek(0, os.SEEK_END)
        data, pos = b"", end
        while pos > 0 and data.count(b"\n") <= n:
            step = min(BLOCK, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
    rows = data.decode(errors="replace").splitlines()
    return rows[-n:]


def error_lines(text: str) -> list[str]:
    """Every ERROR or CRITICAL line of an Odoo log."""
    return [row for row in text.splitlines() if _is_error(row)]


def warning_lines(text: str) -> list[str]:
    return [row for row in text.splitlines() if _is_warning(row)]


def _is_error(row: str) -> bool:
    if " ERROR " not in row and " CRITICAL " not in row:
        return False
    return not _NO_CHART.search(row + " ") and not _ADVICE.search(row)


def _is_warning(row: str) -> bool:
    return " WARNING " in row or bool(_NO_CHART.search(row + " ") or _ADVICE.search(row))


def _rows(table: str, ids: str) -> tuple[str, frozenset[str]]:
    return table.replace(".", "_"), frozenset(re.findall(r"\d+", ids))


def scan(
    path: Path, keep: int = 3, last: bool = True
) -> tuple[int, int, list[str], list[str], int]:
    """One pass over a log: (error lines, warning lines, the first `keep` error lines,
    the warnings of our own steps (deviations/), obsolete records kept).

    A refused DELETE counts as an error unless the next warning is OpenUpgrade's own
    that it kept those very rows; then it counts as records kept. A link refused because it is
    there already, when two records become one, is a warning. A module in an
    inconsistent state is an error after the `last` hop only: before it, check 8 has yet
    to see whether the last hop installs it. While Enterprise's modules are taken out
    (community.py), Odoo says at every step that their code is missing, and which records it
    could not delete: warnings there, for the full load right after it is what counts. The
    same for the missing code while a job without a version hop leaves apps out."""
    errors = warnings = kept = 0
    first: list[str] = []
    own: list[str] = []
    refused: tuple[str, tuple[str, frozenset[str]]] | None = None

    def error(row: str) -> None:
        nonlocal errors
        errors += 1
        if len(first) < keep:
            first.append(row)

    twice: str | None = None  # an UPDATE of a table of links that was refused, not judged yet
    link = ""  # the table of the last one refused because the link was there already
    taking_out = False
    early = _NO_CODE if path.name == STRIP_LOG else None if last else _WAITING
    for row in _file_rows(path):
        if row.startswith(STEP):
            taking_out = row == TAKING_OUT
            if path.name == SAME_LOG:
                early = _NO_CODE if row.startswith(LEAVING_OUT) else None
        if twice and (row.startswith("ERROR: ") or _is_error(row)):
            again = _TWICE.match(row)
            link = again.group(1) if again else ""
            if again:
                warnings += 1
            else:
                error(twice)
            twice = None
        if taking_out:
            warnings += _is_error(row) or _is_warning(row)
        elif _LINK.search(row):
            twice = row
        elif link and (said := _LINK_AGAIN.search(row)) and said.group(1) == link:
            warnings, link = warnings + 1, ""
        elif early and early.search(row):
            warnings += 1
        elif _is_error(row):
            if refused:
                error(refused[0])
            delete = _DELETE.search(row)
            refused = (row, _rows(*delete.groups())) if delete else None
            if not delete:
                error(row)
        elif _is_warning(row):
            warnings += 1
            if refused:
                said = _KEPT.search(row)
                if said and _rows(said.group(2), said.group(1)) == refused[1]:
                    kept += len(refused[1][1])
                else:
                    error(refused[0])
                refused = None
        elif row.startswith(OWN_WARNING):
            own.append(row.split(": ", 2)[-1].strip())
    for row in (refused and refused[0], twice):
        if row:
            error(row)
    return errors, warnings, first, own, kept
