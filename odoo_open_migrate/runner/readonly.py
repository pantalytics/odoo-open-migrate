"""The guard in front of `Runner.query`: one SELECT (or WITH) statement, nothing else.

The guard is the first of three walls. The runner also runs the statement as
a role that can only read (`pg_read_all_data`, not a superuser, so no
`lo_export` or server files) and in a READ ONLY transaction, so a
data-modifying CTE or a `SELECT ... INTO` fails in PostgreSQL even when it
gets past this text check.
"""

import re

from . import RunError

_FIRST_WORD = re.compile(r"\s*([A-Za-z]+)")
_DOLLAR_TAG = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")


def _strip(sql: str) -> tuple[str, list[int]]:
    """The statement without comments, and where its top-level semicolons are.

    Walks the text once, keeping string literals, quoted identifiers and
    dollar-quoted bodies intact so a `;` or `--` inside them does not count.
    """
    out: list[str] = []
    semicolons: list[int] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end < 0 else end
            out.append(" ")
            continue
        if sql.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            if depth:
                raise RunError("not_read_only", "a comment is not closed")
            out.append(" ")
            continue
        if c in "'\"":
            escapes = c == "'" and i > 0 and sql[i - 1] in "eE"
            j = i + 1
            while True:
                if j >= n:
                    raise RunError("not_read_only", "a quoted string is not closed")
                if escapes and sql[j] == "\\":
                    j += 2
                    continue
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            out.append(sql[i : j + 1])
            i = j + 1
            continue
        if c == "$":
            match = _DOLLAR_TAG.match(sql, i)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                if end < 0:
                    raise RunError("not_read_only", "a dollar-quoted string is not closed")
                out.append(sql[i : end + len(tag)])
                i = end + len(tag)
                continue
        if c == ";":
            semicolons.append(len("".join(out)))
        out.append(c)
        i += 1
    return "".join(out), semicolons


def check(sql: str) -> str:
    """The statement, ready to wrap in a subquery, or RunError `not_read_only`."""
    text, semicolons = _strip(sql)
    if semicolons:
        rest = text[semicolons[0] + 1 :]
        if rest.replace(";", "").strip():
            raise RunError("not_read_only", "only one statement at a time")
        text = text[: semicolons[0]]
    match = _FIRST_WORD.match(text)
    if not match or match.group(1).lower() not in ("select", "with"):
        raise RunError("not_read_only", "only a SELECT or WITH statement can be run")
    return text.strip()
