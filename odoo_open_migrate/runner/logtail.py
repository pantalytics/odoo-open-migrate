"""The few log lines a person (or the agent) sees when a hop fails.

A hop's full log stays on the job's disk. What leaves it (the job's error,
the agent's prompt) is the part around the first error, with quoted values
taken out: Odoo and PostgreSQL quote the data they choke on, and that data
is the customer's. Quoted words that look like names (a model, a field, a
table, a module) are kept, since the error makes no sense without them.
"""

import re

TAIL_LINES = 40
BEFORE = 5

_ERROR = re.compile(r"\b(ERROR|CRITICAL)\b|^Traceback ")
_QUOTED = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")
_KEY_VALUE = re.compile(r"\)=\((.*?)\)")  # PostgreSQL: Key (vat)=(NL123) already exists


def _keep_names(match: re.Match) -> str:
    value = match.group(1) if match.group(1) is not None else match.group(2)
    if _NAME.match(value):
        return match.group(0)
    quote = match.group(0)[0]
    return f"{quote}?{quote}"


def redact(line: str) -> str:
    line = _QUOTED.sub(_keep_names, line)
    return _KEY_VALUE.sub(")=(?)", line)


def error_tail(text: str, lines: int = TAIL_LINES) -> str:
    """The lines around the first ERROR, CRITICAL or Traceback, redacted.

    Without any, the last `lines` lines: a process that died without saying
    why still left its last words.
    """
    rows = text.splitlines()
    first = next((i for i, row in enumerate(rows) if _ERROR.search(row)), None)
    if first is None:
        window = rows[-lines:]
    else:
        start = max(0, first - BEFORE)
        window = rows[start : start + lines]
    return "\n".join(redact(row) for row in window)


def error_lines(text: str) -> list[str]:
    """Every ERROR or CRITICAL line of an Odoo log."""
    return [row for row in text.splitlines() if " ERROR " in row or " CRITICAL " in row]


def warning_lines(text: str) -> list[str]:
    return [row for row in text.splitlines() if " WARNING " in row]
