"""Where statements start in SQL read line by line, as psql's lexer sees them.

Follows what psql follows to know a `;` ends a statement: block comments
(nested), `--` comments, single-quoted strings (`''` inside; backslash
escapes in `E'...'`), double-quoted names, and dollar quotes (`$$`,
`$tag$`, only where a token starts: `a$b$` is one name). Strings are read
with `standard_conforming_strings` on, as pg_dump sets it; dumpguard.py
refuses a dump that names the setting anywhere else. psql switches with
what the server says, so dynamic SQL that turns it off is past this
reading; psql's restricted mode is what holds then.
"""

import re

_WORD = re.compile(rb"[A-Za-z_\x80-\xff][A-Za-z0-9_$\x80-\xff]*")
_DOLLAR = re.compile(rb"\$(?:[A-Za-z_\x80-\xff][A-Za-z0-9_\x80-\xff]*)?\$")
_IDENT = re.compile(rb"[A-Za-z0-9_$\x80-\xff]")
_SPACE = b" \t\r\n\f"

CODE, BLOCK, SQUOTE, EQUOTE, DQUOTE, DOLLAR = range(6)


class Scanner:
    def __init__(self):
        self.mode = CODE
        self.depth = 0  # of /* */
        self.tag = b""  # of the open dollar quote
        self.stmt_start = True

    def reset(self) -> None:
        """After COPY data: a statement starts, nothing is open."""
        self.mode, self.depth, self.tag, self.stmt_start = CODE, 0, b"", True

    def starts(self, line: bytes) -> list[tuple[int, bytes]]:
        """(column, first word) of every statement that starts on `line`."""
        out: list[tuple[int, bytes]] = []
        i, n = 0, len(line)
        while i < n:
            mode = self.mode
            if mode == BLOCK:
                close, opn = line.find(b"*/", i), line.find(b"/*", i)
                if close < 0 and opn < 0:
                    break
                if opn >= 0 and (close < 0 or opn < close):
                    self.depth, i = self.depth + 1, opn + 2
                else:
                    self.depth, i = self.depth - 1, close + 2
                    if self.depth == 0:
                        self.mode = CODE
                continue
            if mode in (SQUOTE, EQUOTE):
                i = self._quote(line, i, mode == EQUOTE)
                continue
            if mode == DQUOTE:
                q = line.find(b'"', i)
                if q < 0:
                    break
                if line[q + 1 : q + 2] == b'"':
                    i = q + 2
                else:
                    self.mode, i = CODE, q + 1
                continue
            if mode == DOLLAR:
                q = line.find(self.tag, i)
                if q < 0:
                    break
                self.mode, i = CODE, q + len(self.tag)
                continue
            i = self._code(line, i, out)
        return out

    def _quote(self, line: bytes, i: int, escapes: bool) -> int:
        n = len(line)
        while i < n:
            q = line.find(b"'", i)
            if escapes:
                b = line.find(b"\\", i)
                if b >= 0 and (q < 0 or b < q):
                    i = b + 2
                    continue
            if q < 0:
                return n
            if line[q + 1 : q + 2] == b"'":
                i = q + 2
                continue
            self.mode = CODE
            return q + 1
        return n

    def _code(self, line: bytes, i: int, out: list) -> int:
        c = line[i : i + 1]
        if c in _SPACE:
            return i + 1
        if line.startswith(b"--", i):
            return len(line)
        if line.startswith(b"/*", i):
            self.mode, self.depth = BLOCK, 1
            return i + 2
        if self.stmt_start:
            self.stmt_start = False
            m = _WORD.match(line, i)
            out.append((i, m.group() if m else b""))
        if c == b";":
            self.stmt_start = True
            return i + 1
        if c == b"'":
            before = line[i - 1 : i] if i else b""
            e_string = before in (b"e", b"E") and (i < 2 or not _IDENT.match(line, i - 2))
            self.mode = EQUOTE if e_string else SQUOTE
            return i + 1
        if c == b'"':
            self.mode = DQUOTE
            return i + 1
        if c == b"$":
            m = _DOLLAR.match(line, i)
            if m and not (i and _IDENT.match(line, i - 1)):
                self.mode, self.tag = DOLLAR, m.group()
                return m.end()
            return i + 1
        m = _WORD.match(line, i)
        return m.end() if m else i + 1
