"""What a backup zip without manifest.json says about itself, read from dump.sql.

Cloudpepper's download is `dump.sql` and `filestore/` with no manifest.json
(measured 2026-12-21 on a 19.0 Community download, docs/spikes/backup_formats.md).
The installed modules and the version are then read from the dump itself:
the `COPY public.ir_module_module (...) FROM stdin;` block that pg_dump's
plain format writes, in PostgreSQL's COPY text format.

The dump is streamed line by line and never held whole. Lines outside that
block are skipped, however long; a line inside it over `MAX_LINE` bytes is
refused. Reading stops at the block's closing `\\.`. Columns are found by
the names in the COPY header, never by position: a host can add columns of
its own.
"""

import re
import time
import zipfile

from .backup import _MODULE, _ZIP_ERRORS, MAX_MODULES, Refused
from .enterprise import Installed

# The longest line of the module table we hold in memory; a longer one is
# refused as `dump_unreadable`, never cut.
MAX_LINE = 8 * 1024 * 1024
# How long the module table is looked for. pg_dump writes tables in name order, so
# ir_module_module comes after account_* and ir_attachment: no byte count fits every
# database, and what the zip can unpack is bounded already (backup.py, zip bombs).
MAX_SCAN_SECONDS = 1800
# The header pg_dump's plain format writes for the table. A column name that
# needs it is double-quoted (`_columns` unquotes it).
_HEAD = re.compile(rb"^COPY public\.ir_module_module \((.*)\) FROM stdin;$")
_DEPENDS = re.compile(rb"^COPY public\.ir_module_module_dependency \((.*)\) FROM stdin;$")
_END = b"\\."
_NEEDED = ("name", "state", "latest_version")
_ESCAPES = {
    ord("b"): b"\b",
    ord("f"): b"\f",
    ord("n"): b"\n",
    ord("r"): b"\r",
    ord("t"): b"\t",
    ord("v"): b"\v",
}
_HEX = re.compile(rb"x([0-9A-Fa-f]{1,2})")
_OCT = re.compile(rb"([0-7]{1,3})")


def _columns(header: bytes) -> list[str]:
    """The column names of a COPY header, unquoted."""
    names = []
    for part in header.decode("utf-8").split(", "):
        part = part.strip()
        if len(part) >= 2 and part[0] == part[-1] == '"':
            part = part[1:-1].replace('""', '"')
        names.append(part)
    return names


def unescape(field: bytes) -> str | None:
    """One field of COPY's text format: `\\N` is NULL, backslash escapes decoded."""
    if field == b"\\N":
        return None
    if b"\\" not in field:
        return field.decode("utf-8")
    out = bytearray()
    i, n = 0, len(field)
    while i < n:
        c = field[i]
        if c != 0x5C or i + 1 == n:  # not a backslash, or a trailing one kept as is
            out.append(c)
            i += 1
            continue
        nxt = field[i + 1]
        if nxt in _ESCAPES:
            out += _ESCAPES[nxt]
            i += 2
        elif m := _HEX.match(field, i + 1):
            out.append(int(m.group(1), 16))
            i = m.end()
        elif m := _OCT.match(field, i + 1):
            out.append(int(m.group(1), 8) & 0xFF)
            i = m.end()
        else:  # any other character after a backslash stands for itself
            out.append(nxt)
            i += 2
    return out.decode("utf-8")


def _lines(stream):
    """The dump's lines without their newline; `None` for a line over MAX_LINE bytes.

    `readline` with a limit never reads more than MAX_LINE + 1 bytes into memory;
    the rest of an over-long line is read past in pieces of the same size.
    """
    while True:
        line = stream.readline(MAX_LINE + 1)
        if not line:
            return
        if line.endswith(b"\n"):
            yield line[:-1].removesuffix(b"\r")
            continue
        if len(line) <= MAX_LINE:  # the last line, with no newline after it
            yield line
            return
        while line and not line.endswith(b"\n"):
            line = stream.readline(MAX_LINE + 1)
        yield None


def installed_modules(stream, called: str) -> dict[str, str | None]:
    """{name: latest_version} of the installed modules, from a plain-format dump stream.

    `called` is "The file ..." for the refusals. Raises `Refused`.
    """
    head = stream.read(5)
    if head == b"PGDMP":
        raise Refused(
            "dump_custom_format",
            f"{called} holds a dump.sql in pg_dump's custom format, not plain SQL",
        )
    deadline = time.monotonic() + MAX_SCAN_SECONDS
    lines = _lines(_Prefixed(head, stream))
    for n, line in enumerate(lines):
        if n % 4096 == 0 and time.monotonic() > deadline:
            raise Refused(
                "dump_unreadable",
                f"{called} has a dump.sql whose module table was not found "
                f"within {MAX_SCAN_SECONDS // 60} minutes",
            )
        if line is None:
            continue
        match = _HEAD.match(line)
        if match:
            return _block(lines, _columns(match.group(1)), called)
    raise Refused(
        "no_manifest",
        f"{called} has no manifest.json at its top, and its dump.sql has no module table",
    )


def _block(lines, columns: list[str], called: str) -> dict[str, str | None]:
    missing = [c for c in _NEEDED if c not in columns]
    if missing:
        raise Refused(
            "dump_unreadable",
            f"the module table in dump.sql has no column {', '.join(missing)}",
        )
    at = {c: columns.index(c) for c in _NEEDED}
    modules: dict[str, str | None] = {}
    for line in lines:
        if line is None:
            raise Refused("dump_unreadable", f"a line of the module table is over {MAX_LINE} bytes")
        if line == _END:
            return modules
        fields = line.split(b"\t")
        if len(fields) != len(columns):
            raise Refused("dump_unreadable", "a row of the module table does not fit its header")
        try:
            state = unescape(fields[at["state"]])
            if state != "installed":
                continue
            name = unescape(fields[at["name"]])
            version = unescape(fields[at["latest_version"]])
        except UnicodeDecodeError:
            raise Refused("dump_unreadable", "the module table in dump.sql is not UTF-8") from None
        if name is None or not _MODULE.match(name):
            raise Refused(
                "bad_module_name",
                "dump.sql lists a module name that is not an Odoo module name",
            )
        modules[name] = version
        if len(modules) > MAX_MODULES:
            raise Refused("too_many_modules", f"dump.sql lists more than {MAX_MODULES} modules")
    raise Refused("dump_unreadable", f"{called} has a dump.sql that ends inside the module table")


class _Prefixed:
    """A stream with the bytes already read from it put back in front."""

    def __init__(self, head: bytes, stream):
        self._head = head
        self._stream = stream

    def readline(self, limit: int) -> bytes:
        if not self._head:
            return self._stream.readline(limit)
        head, self._head = self._head, b""
        nl = head.find(b"\n")
        if nl >= 0:  # a line shorter than the five bytes read
            self._head = head[nl + 1 :]
            return head[: nl + 1]
        if len(head) >= limit:
            return head
        return head + self._stream.readline(limit - len(head))


def read_licences(path, called: str = "The file") -> list[Installed]:
    """Author, licence and dependencies of every installed module, from dump.sql.

    pg_dump writes tables in name order: the dependency table comes right after
    the module table, so this stops where `installed_modules` does, a table later.
    """
    rows: dict[str, dict] = {}
    try:
        with zipfile.ZipFile(path) as zf, zf.open("dump.sql") as stream:
            deadline = time.monotonic() + MAX_SCAN_SECONDS
            lines = _lines(stream)
            for row in _table(lines, _HEAD, ("id", "name", "state", "author", "license"), deadline):
                if row["state"] == "installed" and row["name"]:
                    rows[row["id"]] = row | {"depends": []}
            for row in _table(lines, _DEPENDS, ("module_id", "name"), deadline):
                if row["module_id"] in rows and row["name"]:
                    rows[row["module_id"]]["depends"].append(row["name"])
    except _ZIP_ERRORS as exc:
        raise Refused("dump_unreadable", f"dump.sql cannot be read from the zip ({exc})") from None
    if not rows:
        raise Refused("dump_unreadable", f"{called} has a dump.sql that lists no installed modules")
    return [
        Installed(r["name"], r["author"] or "", r["license"] or "", tuple(r["depends"]))
        for r in rows.values()
    ]


def _table(lines, head: re.Pattern, wanted: tuple[str, ...], deadline: float):
    """The rows of one COPY block as {column: value}, read on from where `lines` is."""
    for n, line in enumerate(lines):
        if n % 4096 == 0 and time.monotonic() > deadline:
            break
        match = head.match(line) if line is not None else None
        if match:
            columns = _columns(match.group(1))
            if missing := [c for c in wanted if c not in columns]:
                raise Refused(
                    "dump_unreadable", f"a table in dump.sql has no column {', '.join(missing)}"
                )
            at = {c: columns.index(c) for c in wanted}
            for row in lines:
                if row == _END:
                    return
                fields = row.split(b"\t") if row is not None else []
                if len(fields) != len(columns):
                    raise Refused("dump_unreadable", "a row in dump.sql does not fit its header")
                try:
                    yield {c: unescape(fields[i]) for c, i in at.items()}
                except UnicodeDecodeError:
                    raise Refused("dump_unreadable", "dump.sql is not UTF-8") from None
            break
    raise Refused("dump_unreadable", "dump.sql's module tables cannot be read to their end")


def read_dump(zf, called: str) -> dict[str, str | None]:
    """The installed modules from the zip's dump.sql, any zip error as `dump_unreadable`."""
    try:
        with zf.open("dump.sql") as stream:
            return installed_modules(stream, called)
    except _ZIP_ERRORS as exc:
        raise Refused("dump_unreadable", f"dump.sql cannot be read from the zip ({exc})") from None
