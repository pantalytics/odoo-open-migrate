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
OWN_WARNING = tuple(f"WARNING:  {d.name}: " for d in deviations.ALL)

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


# OpenUpgrade tries to delete the records a module no longer has. One that is still in use
# (a demo customer with an order) is refused by PostgreSQL, and OpenUpgrade then keeps it:
# an ERROR of the refused DELETE, right before a WARNING that says so.
_RECORD = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ ")
_DELETE = re.compile(
    r""" odoo\.sql_db: bad query: b?['"]+DELETE FROM "(\w+)" WHERE id IN \(([\d, ]+)\)"""
)
_KEPT = re.compile(
    r"openupgrade_framework\S*: Could not delete obsolete record with ids "
    r"\[([\d, ]+)\] of model ([a-z0-9_.]+):"
)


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
    return " ERROR " in row or " CRITICAL " in row


def _is_warning(row: str) -> bool:
    return " WARNING " in row


def _ids(text: str) -> set[str]:
    return {i.strip() for i in text.split(",") if i.strip()}


def _kept(error: str, row: str) -> bool:
    """`error` is a refused DELETE, and `row` says OpenUpgrade kept those very records."""
    delete, kept = _DELETE.search(error), _KEPT.search(row)
    return bool(
        delete
        and kept
        and kept.group(2).replace(".", "_") == delete.group(1)
        and _ids(delete.group(2)) <= _ids(kept.group(1))
    )


def scan(path: Path, keep: int = 3) -> tuple[int, int, list[str], list[str]]:
    """One pass over a log: (error lines, warning lines, the first `keep` error lines,
    the warnings of our own steps, deviations/). A record OpenUpgrade kept because it is
    still in use is its warning, not an error."""
    errors = warnings = 0
    first: list[str] = []
    own: list[str] = []
    pending: str | None = None  # a refused DELETE, until the next record says what became of it

    def count(row: str) -> None:
        nonlocal errors
        errors += 1
        if len(first) < keep:
            first.append(row)

    for row in _file_rows(path):
        if pending and _RECORD.match(row):
            if not _kept(pending, row):
                count(pending)
            pending = None
        if _is_error(row):
            if _DELETE.search(row):
                pending = row
            else:
                count(row)
        elif _is_warning(row):
            warnings += 1
        elif row.startswith(OWN_WARNING):
            own.append(row.split(": ", 2)[-1].strip())
    if pending:
        count(pending)
    return errors, warnings, first, own
