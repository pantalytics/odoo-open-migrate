"""The guard in front of every read-only query: one SELECT (or WITH) statement.

`check(sql)` is the one text guard. `Runner.query` calls it, and so do the
pipeline's query and the agent's SQL check, so the agent, the MCP and the
quality checks all pass the same door. EXPLAIN is refused (it is not a
SELECT, and `EXPLAIN ANALYZE` runs the statement).

The guard is the first of three walls. The runner also runs the statement as
a role that can only read (`pg_read_all_data`, not a superuser, so no
`lo_export` or server files) and in a READ ONLY transaction, so a
data-modifying CTE or a `SELECT ... INTO` fails in PostgreSQL even when it
gets past this text check. The statement goes to `psql -c`, which sends it
to the server as it is, and a backslash outside a literal is refused here
anyway: psql reads `\\!`, `\\c`, `\\o`, `\\g` and `\\gexec` as its own
commands when SQL comes on stdin, and those run on the database container.
"""

import re

from .. import sqltext
from . import RunError

_FIRST_WORD = re.compile(r"\s*([A-Za-z]+)")


def check(sql: str) -> str:
    """The statement, ready to wrap in a subquery, or RunError `not_read_only`."""
    try:
        parts = sqltext.split(sql)
    except sqltext.Unclosed as exc:
        raise RunError("not_read_only", str(exc)) from None
    if sqltext.has_backslash(parts):
        raise RunError("not_read_only", "a backslash outside a quoted string is not SQL")
    text = ""
    for i, (kind, part) in enumerate(parts):
        if kind == sqltext.CODE and ";" in part:
            before, rest = part.split(";", 1)
            text += before
            tail = sqltext.code(parts[i + 1 :])
            if (rest + tail).replace(";", "").strip():
                raise RunError("not_read_only", "only one statement at a time")
            break
        text += " " if kind == sqltext.COMMENT else part
    match = _FIRST_WORD.match(text)
    if not match or match.group(1).lower() not in ("select", "with"):
        raise RunError("not_read_only", "only a SELECT or WITH statement can be run")
    return text.strip()
