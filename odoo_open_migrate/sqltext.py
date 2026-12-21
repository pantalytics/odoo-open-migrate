"""SQL text split into code, literals and comments, for the text guards.

Two guards read SQL before it reaches PostgreSQL: `runner/readonly.py` (the
agent's and the MCP's queries) and `recipe.Fix.validate` (a fix's body).
Both need to know what is code and what is inside a string literal, a
quoted identifier or a dollar-quoted body, so a `;`, `--` or backslash in a
customer's value does not count. This module only splits; it imports
nothing of the package, so both can use it without an import cycle.
"""

import re

_DOLLAR_TAG = re.compile(r"\$([A-Za-z_\u0080-\U0010ffff][A-Za-z0-9_\u0080-\U0010ffff]*)?\$")

CODE, LITERAL, COMMENT = "code", "literal", "comment"


class Unclosed(ValueError):
    """A comment, quoted string or dollar body that does not end."""


def split(sql: str) -> list[tuple[str, str]]:
    """`sql` as (kind, text) parts, in order; joined, the texts give `sql` back."""
    parts: list[tuple[str, str]] = []
    code_start, i, n = 0, 0, len(sql)

    def flush(upto: int) -> None:
        if upto > code_start:
            parts.append((CODE, sql[code_start:upto]))

    while i < n:
        c = sql[i]
        end = -1
        kind = ""
        if sql.startswith("--", i):
            # PostgreSQL ends a line comment at a newline or a carriage return.
            ends = [e for e in (sql.find("\n", i), sql.find("\r", i)) if e >= 0]
            end, kind = (min(ends) if ends else n), COMMENT
        elif sql.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif sql.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            if depth:
                raise Unclosed("a comment is not closed")
            end, kind = j, COMMENT
        elif c in "'\"":
            escapes = c == "'" and _escape_prefix(sql, i)
            j = i + 1
            while True:
                if j >= n:
                    raise Unclosed("a quoted string is not closed")
                if escapes and sql[j] == "\\":
                    j += 2
                    continue
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            end, kind = j + 1, LITERAL
        elif c == "$" and (match := _DOLLAR_TAG.match(sql, i)) and not _in_name(sql, i):
            tag = match.group(0)
            close = sql.find(tag, match.end())
            if close < 0:
                raise Unclosed("a dollar-quoted string is not closed")
            end, kind = close + len(tag), LITERAL
        if kind:
            flush(i)
            parts.append((kind, sql[i:end]))
            i = code_start = end
            continue
        i += 1
    flush(n)
    return parts


def _escape_prefix(sql: str, i: int) -> bool:
    """The quote at `i` opens an E'' string: an `e` before it that is a word of its own.

    `name'..'`, `date'..'` and `type'..'` are typed literals, standard strings
    where a backslash is an ordinary character; only a lone `E` is the prefix.
    """
    if i < 1 or sql[i - 1] not in "eE":
        return False
    return i < 2 or not _name_char(sql[i - 2])


def _name_char(c: str) -> bool:
    # PostgreSQL counts every byte from 0x80 up as part of a name.
    return c.isalnum() or c in "_$" or ord(c) >= 0x80


def _in_name(sql: str, i: int) -> bool:
    """The `$` at `i` is part of a name (`a$b$`), so it opens no dollar body."""
    return i > 0 and _name_char(sql[i - 1])


def code(parts: list[tuple[str, str]], literal: str = "''") -> str:
    """The code alone: each comment a space, each literal `literal`."""
    return "".join(t if k == CODE else (literal if k == LITERAL else " ") for k, t in parts)


def has_backslash(parts: list[tuple[str, str]]) -> bool:
    """A backslash outside every literal: psql would read it as a meta-command."""
    return any("\\" in t for k, t in parts if k != LITERAL)
