"""dump.sql checked line by line on its way into psql.

psql reads more than SQL: a line such as `\\! id` runs a shell command in
the database container, `\\o |cmd` and `\\copy` do the same by other means,
`\\i` reads a file. Measured 2026-12-21 against postgres:16 (psql 16.16):
`\\! id` in a dump gave uid 0 when psql ran as root, and a meta-command
also runs in the middle of a line (`SELECT 1; \\! id`).

Three layers, the first two here (docs/spikes/restore_isolation.md):

1. **This filter, an early refusal with a named reason.** Outside COPY's
   data, a line whose first non-blank character is a backslash is refused
   (`dump_meta_command`), with one exception: pg_dump 16.10+ and 17.6+
   write `\\restrict <key>` as the first meta-command and `\\unrestrict
   <key>` with the same key as the last line; those two are taken out
   (an empty line in their place) and nothing else may follow the second.
   A statement that starts with COPY must be pg_dump's own header line,
   `COPY <table> (<columns>) FROM stdin;`, alone on its line; any other
   COPY (`TO PROGRAM`, `FROM PROGRAM`, a server file) is `dump_bad_copy`.
   Data lines (between that header and the `\\.` line) pass untouched.
2. **psql's own restricted mode.** The stream starts with `\\restrict
   <random key>`: from there psql refuses every meta-command but
   `\\unrestrict` with that key, whatever this filter missed (a
   meta-command in mid-line, a COPY header psql reads differently). That
   refusal ends the restore and is reported as `dump_meta_command` too.
3. **PostgreSQL's privileges.** The restore runs as the database's owner,
   not a superuser (dockerbase.py): COPY PROGRAM, server files,
   `lo_export`, `ALTER SYSTEM`, untrusted languages and C functions are
   refused by the server itself.

What this filter does not do: it tracks statements by `;` without reading
quotes, so a `;` or the word COPY inside a string can refuse a backup that
is fine (never the other way round: a meta-command inside a string is not
run by psql either). Dynamic SQL (`EXECUTE` in a function or `DO` block) is
not looked into here; layer 3 is what stops that.
"""

import re

from . import RunError

META = "dump_meta_command"
BAD_COPY = "dump_bad_copy"
CHUNK = 1 << 20
MAX_LINE = 8 * 1024 * 1024  # a line outside the table data, held whole to check it
_RESTRICT = re.compile(rb"^\\restrict ([A-Za-z0-9]{1,64})\r?\n?$")
_UNRESTRICT = re.compile(rb"^\\unrestrict ([A-Za-z0-9]{1,64})\r?\n?$")
# pg_dump's header: schema-qualified names and columns, a name in double quotes when it needs them.
_HEADER = re.compile(rb'^COPY (?:[A-Za-z0-9_.,() ]|"(?:[^"\r\n]|"")*")+ FROM stdin;\r?\n?$')
_END = (b"\\.\n", b"\\.\r\n", b"\\.")
_WORD = re.compile(rb"[A-Za-z_][A-Za-z0-9_$]*")
SENTENCE = (
    "dump.sql holds a psql command ({what}), which a backup made by Odoo or pg_dump "
    "never does; nothing of it was run"
)


def refuse(what: str) -> RunError:
    return RunError(META, SENTENCE.format(what=what))


class GuardedDump:
    """A file-like `read` over `stream` (dump.sql), checked; raises RunError when refused.

    `key` is psql's restricted-mode key for this restore (letters and digits)."""

    def __init__(self, stream, key: str):
        if not re.fullmatch(r"[A-Za-z0-9]{8,64}", key):
            raise ValueError("the restrict key is letters and digits, 8 to 64 of them")
        self._stream = stream
        self._out = bytearray(b"\\restrict " + key.encode() + b"\n")
        self._in_data = False
        self._at_line_start = True
        self._stmt_start = True
        self._comment = 0  # depth of /* */ at a statement's start
        self._seen_meta = False  # a \restrict was taken out, or a statement came first
        self._restrict_key: bytes | None = None
        self._ended = False  # \unrestrict seen: only blank lines may follow
        self._eof = False
        self.line_no = 0

    def read(self, size: int = -1) -> bytes:
        want = CHUNK if size is None or size < 0 else max(1, size)
        while len(self._out) < want and not self._eof:
            self._step()
        out = bytes(self._out[:want])
        del self._out[:want]
        return out

    # -- one piece of input -------------------------------------------------

    def _step(self) -> None:
        if self._in_data:
            piece = self._stream.readline(CHUNK)
            if not piece:
                self._eof = True
                return
            start = self._at_line_start
            self._at_line_start = piece.endswith(b"\n")
            if start:
                self.line_no += 1
                if piece in _END:
                    self._in_data = False
                    self._stmt_start = True
            self._out += piece
            return
        line = self._stream.readline(MAX_LINE + 1)
        if not line:
            self._eof = True
            return
        if len(line) > MAX_LINE and not line.endswith(b"\n"):
            raise RunError(
                "dump_unreadable",
                f"a line of dump.sql outside its table data is over {MAX_LINE} bytes",
            )
        self.line_no += 1
        self._out += self._line(line)

    def _line(self, line: bytes) -> bytes:
        bare = line.lstrip(b" \t")
        if self._ended:
            if line.strip():
                raise refuse(f"text after \\unrestrict, line {self.line_no}")
            return line
        if bare.startswith(b"\\"):
            return self._meta(bare)
        if self._scan(line):
            if not _HEADER.match(line):
                raise RunError(
                    BAD_COPY,
                    f"dump.sql has a COPY on line {self.line_no} that is not pg_dump's "
                    "COPY ... FROM stdin; nothing of it was run",
                )
            self._in_data = True
            self._at_line_start = True
        return line

    def _meta(self, bare: bytes) -> bytes:
        if m := _RESTRICT.match(bare):
            if self._seen_meta or self._restrict_key is not None:
                raise refuse(f"a \\restrict that is not the first, line {self.line_no}")
            self._restrict_key, self._seen_meta = m.group(1), True
            return b"\n"
        if m := _UNRESTRICT.match(bare):
            if self._restrict_key is None or m.group(1) != self._restrict_key:
                raise refuse(f"an \\unrestrict without its \\restrict, line {self.line_no}")
            self._ended = True
            return b"\n"
        word = re.match(rb"\\([A-Za-z!?;]*)", bare).group(1).decode("ascii")
        raise refuse(f"\\{word[:20]} on line {self.line_no}")

    def _scan(self, line: bytes) -> bool:
        """Follow statement starts through `line`; True when one starts with COPY at column 0."""
        i, n = 0, len(line)
        while i < n:
            if self._comment:
                close, opn = line.find(b"*/", i), line.find(b"/*", i)
                if close < 0 and opn < 0:
                    return False
                if opn >= 0 and (close < 0 or opn < close):
                    self._comment, i = self._comment + 1, opn + 2
                else:
                    self._comment, i = self._comment - 1, close + 2
                continue
            if self._stmt_start:
                c = line[i : i + 1]
                if c in (b" ", b"\t", b"\r", b"\n"):
                    i += 1
                    continue
                if line.startswith(b"--", i):
                    return False
                if line.startswith(b"/*", i):
                    self._comment, i = 1, i + 2
                    continue
                self._stmt_start = False
                self._seen_meta = True  # \restrict only before the first statement
                m = _WORD.match(line, i)
                if m and m.group().lower() == b"copy":
                    if i != 0:
                        raise RunError(
                            BAD_COPY,
                            f"dump.sql has a COPY on line {self.line_no} that does not start "
                            "its line, which pg_dump never writes; nothing of it was run",
                        )
                    return True
                continue
            semi = line.find(b";", i)
            if semi < 0:
                return False
            self._stmt_start, i = True, semi + 1
        return False
