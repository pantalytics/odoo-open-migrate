"""The guard in front of every read-only query: one SELECT (or WITH) statement.

`check(sql)` is the one text guard. `Runner.query` calls it, and so do the
pipeline's query and the agent's SQL check, so the agent, the MCP and the
quality checks all pass the same door. EXPLAIN is refused (it is not a
SELECT, and `EXPLAIN ANALYZE` runs the statement).

The guard is two walls in itself: the lexer's one-statement check, and a
list of words that start or steer a statement or a transaction (SET, COMMIT,
COPY, DO, ...) refused anywhere in the code, which holds if the lexer is
ever wrong about where a literal ends. The runner also runs the statement as
a role that can only read (`pg_read_all_data`, not a superuser, so no
`lo_export` or server files), whose own setting and the connection's both
start a READ ONLY transaction, so a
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
# The second wall, which does not trust the lexer to have found every
# statement: words that only start or steer a statement or a transaction are
# refused anywhere in the code. A column of that name is written in quotes.
# Words that are never a column in Odoo's tables. start, end, copy, release
# and lock are left out: Odoo has columns by those names.
_STATEMENT_WORDS = frozenset(
    {"set", "reset", "commit", "rollback", "begin", "abort", "savepoint"}
    | {"prepare", "execute", "do", "call", "listen", "notify", "vacuum", "discard"}
)
_WORD = re.compile(r"(?<![A-Za-z0-9_$])([A-Za-z]+)(?![A-Za-z0-9_$])")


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
    code = sqltext.code(parts)
    if any(ord(c) >= 0x80 for c in code):
        # PostgreSQL reads such characters as part of names (dollar-quote tags
        # included), this lexer may not: refuse rather than guess.
        raise RunError("not_read_only", "write names in plain ASCII or quote them")
    _statement_words(code)
    return text.strip()


def _statement_words(code: str) -> None:
    """RunError `not_read_only` for a word that only starts another statement."""
    words = [w.lower() for w in _WORD.findall(code)]
    for word in words:
        if word in _STATEMENT_WORDS:
            raise RunError(
                "not_read_only",
                f"{word.upper()} is not part of a SELECT; quote a column of that name",
            )
