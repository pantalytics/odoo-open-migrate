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
   Statements are followed as psql's lexer follows them (sqlscan.py:
   comments, quotes, dollar quotes). One that starts with COPY must be
   pg_dump's own header line, `COPY <table> (<columns>) FROM stdin;`, alone
   on its line; any other COPY (`TO PROGRAM`, `FROM PROGRAM`, a server
   file) is `dump_bad_copy`. Data lines (between that header and the `\\.`
   line) pass untouched. Extensions: see `TRUSTED`, `MADE_BY_ADMIN` and
   `ALWAYS_THERE`; any other is `extension_not_allowed`. The setting
   `NEWER_SETTING` is taken out too. A dump that ends inside a COPY or
   without pg_dump's last line is `dump_unreadable`: psql reads the end of
   the file as the end of the data and says nothing.
2. **psql's own restricted mode.** The stream starts with `\\restrict
   <random key>`: from there psql refuses every meta-command but
   `\\unrestrict` with that key, whatever this filter missed (a
   meta-command in mid-line, a statement psql reads differently because
   dynamic SQL switched `standard_conforming_strings` off). That refusal
   ends the restore and is reported as `dump_meta_command` too.
3. **PostgreSQL's privileges.** The restore runs as the database's owner,
   not a superuser (dockerbase.py): COPY PROGRAM, server files,
   `lo_export`, `ALTER SYSTEM`, untrusted languages and C functions are
   refused by the server itself.

What this filter does not do: dynamic SQL (`EXECUTE` in a function or `DO`
block) is not looked into; layers 2 and 3 are what stop that. Its own
mistakes are refusals of a backup that is fine, not passes.
"""

import re

from . import RunError
from .sqlscan import Scanner

META = "dump_meta_command"
BAD_COPY = "dump_bad_copy"
CHUNK = 1 << 20
MAX_LINE = 8 * 1024 * 1024  # a line outside the table data, held whole to check it
_RESTRICT = re.compile(rb"^\\restrict ([A-Za-z0-9]{1,64})\r?\n?$")
_UNRESTRICT = re.compile(rb"^\\unrestrict ([A-Za-z0-9]{1,64})\r?\n?$")
# pg_dump's header: schema-qualified names and columns, a name in double quotes when it needs them.
_HEADER = re.compile(rb'^COPY (?:[A-Za-z0-9_.,() ]|"(?:[^"\r\n]|"")*")+ FROM stdin;\r?\n?$')
_END = (b"\\.\n", b"\\.\r\n", b"\\.")
NO_EXTENSION = "extension_not_allowed"
# Trusted in postgres:16.16 (`trusted = true` in their control files, measured): the
# database's owner creates them itself, so the dump's COMMENT ON EXTENSION works too.
TRUSTED = frozenset(
    [
        "btree_gin",
        "btree_gist",
        "citext",
        "cube",
        "dict_int",
        "fuzzystrmatch",
        "hstore",
        "intarray",
        "isn",
        "lo",
        "ltree",
        "pg_trgm",
        "pgcrypto",
        "seg",
        "tablefunc",
        "tcn",
        "tsm_system_rows",
        "tsm_system_time",
        "unaccent",
        "uuid-ossp",
    ]
)
# Common on managed hosts, read-only statistics, shipped in the image but not trusted:
# made by the admin in the still empty database before the restore (`wanted`), and the
# dump's own lines for them taken out.
MADE_BY_ADMIN = frozenset({"pg_stat_statements", "pg_buffercache"})
# Always in the database (pg_catalog); older pg_dump writes its CREATE and COMMENT.
ALWAYS_THERE = frozenset({"plpgsql"})
# Anything else is refused: postgres_fdw and dblink reach the network, adminpack files.
_EXT = re.compile(
    rb'^CREATE EXTENSION IF NOT EXISTS ("?)([a-z0-9_-]{1,63})\1'
    rb" WITH SCHEMA ([a-z_][a-z0-9_]*);\r?\n?$"
)
_EXT_COMMENT = re.compile(
    rb"^COMMENT ON EXTENSION (\"?)([a-z0-9_-]{1,63})\1 IS '(?:[^']|'')*';\r?\n?$"
)
_CREATE_EXT = re.compile(rb"CREATE\s+EXTENSION\b", re.I)
_COMMENT_EXT = re.compile(rb"COMMENT\s+ON\s+EXTENSION\b", re.I)
_SCS = b"standard_conforming_strings"
_SCS_ON = b"SET standard_conforming_strings = on;"
# pg_dump 17's preamble; PostgreSQL 16 does not know the setting and stops the restore.
# 0 is "no limit", the default, so nothing is lost. Any other value is left to fail.
NEWER_SETTING = b"SET transaction_timeout = 0;"
# pg_dump's first and last words. One with the first and not the last was cut off.
_BEGIN = b"-- PostgreSQL database dump"
_COMPLETE = b"-- PostgreSQL database dump complete"
PRESCAN = 16 * 1024**2  # pg_dump writes extensions before any table
SENTENCE = (
    "dump.sql holds a psql command ({what}), which a backup made by Odoo or pg_dump "
    "never does; nothing of it was run"
)


def refuse(what: str) -> RunError:
    return RunError(META, SENTENCE.format(what=what))


class GuardedDump:
    """A file-like `read` over `stream` (dump.sql), checked; raises RunError when refused.

    `key` is psql's restricted-mode key for this restore (letters and digits);
    `made` the extensions of `MADE_BY_ADMIN` the admin made beforehand (`wanted`)."""

    def __init__(self, stream, key: str, made: frozenset[str] = frozenset()):
        if not re.fullmatch(r"[A-Za-z0-9]{8,64}", key):
            raise ValueError("the restrict key is letters and digits, 8 to 64 of them")
        self._stream = stream
        self._out = bytearray(b"\\restrict " + key.encode() + b"\n")
        self._in_data = False
        self._at_line_start = True
        self._sql = Scanner()
        self._made = frozenset(made)
        self._seen_meta = False  # a \restrict was taken out, or a statement came first
        self._restrict_key: bytes | None = None
        self._ended = False  # \unrestrict seen: only blank lines may follow
        self._eof = False
        self._whole = True  # False between pg_dump's first line and its last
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
                raise self._cut_off()
            start = self._at_line_start
            self._at_line_start = piece.endswith(b"\n")
            if start:
                self.line_no += 1
                if piece in _END:
                    self._in_data = False
                    self._sql.reset()
            self._out += piece
            return
        line = self._stream.readline(MAX_LINE + 1)
        if not line:
            if not self._whole:
                raise self._cut_off()
            self._eof = True
            return
        if len(line) > MAX_LINE and not line.endswith(b"\n"):
            raise RunError(
                "dump_unreadable",
                f"a line of dump.sql outside its table data is over {MAX_LINE} bytes",
            )
        self.line_no += 1
        if line.startswith(_BEGIN):
            self._whole = line.rstrip() == _COMPLETE
        self._out += self._line(line)

    def _cut_off(self) -> RunError:
        return RunError(
            "dump_unreadable",
            f"dump.sql stops halfway, on line {self.line_no}, so records are missing. "
            "Make a new backup.",
        )

    def _line(self, line: bytes) -> bytes:
        bare = line.lstrip(b" \t")
        if self._ended:
            if line.strip():
                raise refuse(f"text after \\unrestrict, line {self.line_no}")
            return line
        if bare.startswith(b"\\"):
            return self._meta(bare)
        if _SCS in line.lower() and line.rstrip(b"\r\n") != _SCS_ON:
            raise refuse(f"a change of standard_conforming_strings, line {self.line_no}")
        for col, word in self._sql.starts(line):
            self._seen_meta = True  # \restrict only before the first statement
            word = word.lower()
            if word == b"copy":
                return self._copy(line, col)
            if word == b"set" and col == 0 and line.rstrip(b"\r\n") == NEWER_SETTING:
                self._sql.reset()
                return b"\n"
            if word == b"create" and _CREATE_EXT.match(line, col):
                return self._extension(line, col, _EXT)
            if word == b"comment" and _COMMENT_EXT.match(line, col):
                return self._extension(line, col, _EXT_COMMENT)
        return line

    def _copy(self, line: bytes, col: int) -> bytes:
        if col != 0 or not _HEADER.match(line):
            raise RunError(
                BAD_COPY,
                f"dump.sql has a COPY on line {self.line_no} that is not pg_dump's "
                "COPY ... FROM stdin on its own line; nothing of it was run",
            )
        self._in_data = True
        self._at_line_start = True
        return line

    def _extension(self, line: bytes, col: int, form: re.Pattern) -> bytes:
        m = form.match(line) if col == 0 else None
        name = m.group(2).decode() if m else ""
        if name in TRUSTED:
            return line
        if name in ALWAYS_THERE:
            self._sql.reset()
            return b"\n"
        if name in MADE_BY_ADMIN and name in self._made:
            if form is _EXT and m.group(3) != b"public":
                raise _no_extension(name or "?", self.line_no)
            self._sql.reset()
            return b"\n"
        raise _no_extension(name or "written another way", self.line_no)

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


def _no_extension(name: str, line_no: int) -> RunError:
    return RunError(
        NO_EXTENSION,
        f"dump.sql asks for the PostgreSQL extension {name} on line {line_no}, which we do "
        "not install; nothing of it was run",
    )


def wanted(stream) -> frozenset[str]:
    """The extensions of `MADE_BY_ADMIN` the dump creates, in pg_dump's form, from its head:
    up to its first table or COPY, at most `PRESCAN` bytes."""
    names, read = set(), 0
    while read < PRESCAN:
        line = stream.readline(64 * 1024)
        if not line:
            break
        read += len(line)
        if line.startswith((b"CREATE TABLE", b"COPY ")):
            break
        m = _EXT.match(line)
        if m and m.group(2).decode() in MADE_BY_ADMIN and m.group(3) == b"public":
            names.add(m.group(2).decode())
    return frozenset(names)
