import io
import re

import pytest

from odoo_open_migrate.runner import RunError
from odoo_open_migrate.runner.dumpguard import GuardedDump

KEY = "abcdef0123456789"
DUMPKEY = "thb3eV3X6pJz4eJtPqEbVNv0ao4wlR4uMt8SMe0iOAMbCwQkt3p8dtCXFjjwlsN"

# What pg_dump 16.16 writes, cut down (measured 2026-12-21, docs/spikes/restore_isolation.md).
GENUINE = f"""--
-- PostgreSQL database dump
--

\\restrict {DUMPKEY}

SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
COMMENT ON EXTENSION pg_trgm IS 'text similarity, copy of it';
CREATE TABLE public.t (a text, "b;c" text);
CREATE VIEW public.v AS SELECT regexp_replace(a, '\\s+', ' ') AS a FROM public.t;
/* a comment
   COPY that is not a statement */
COPY public.t (a, "b;c") FROM stdin;
\\\\! id\t\\N
\\\\.\tx
plain\trow
\\.
COPY public.ir_module_module (id, name) FROM stdin;
1\tbase
\\.

--
-- PostgreSQL database dump complete
--

\\unrestrict {DUMPKEY}

""".encode()


def run(data: bytes, chunk: int = 7) -> bytes:
    guard, out = GuardedDump(io.BytesIO(data), KEY), b""
    while part := guard.read(chunk):
        out += part
    return out


def refused(data: bytes) -> RunError:
    with pytest.raises(RunError) as err:
        run(data)
    return err.value


def test_a_genuine_dump_passes_byte_for_byte_but_its_restrict_lines():
    out = run(GENUINE)
    assert out.startswith(f"\\restrict {KEY}\n".encode())
    want = re.sub(rb"(?m)^\\(un)?restrict \w+$", b"", GENUINE)
    assert out[len(f"\\restrict {KEY}\n") :] == want
    assert run(GENUINE, 1 << 20) == out


def test_a_dump_without_restrict_passes_too():
    old = re.sub(rb"(?m)^\\(un)?restrict \w+\n", b"", GENUINE)
    assert run(old) == f"\\restrict {KEY}\n".encode() + old


@pytest.mark.parametrize(
    "line",
    [
        "\\! id",
        "  \\! id",
        "\\o /tmp/x",
        "\\o |id",
        "\\i /etc/passwd",
        "\\ir x.sql",
        "\\copy t from program 'id'",
        "\\gexec",
        "\\set x 1",
        "\\setenv X 1",
        "\\connect other",
        "\\unrestrict nokey",
        "\\",
    ],
)
def test_a_psql_command_outside_data_is_refused(line):
    err = refused(f"SELECT 1;\n{line}\nSELECT 2;\n".encode())
    assert err.reason == "dump_meta_command" and "nothing of it was run" in err.detail


def test_a_psql_command_after_the_data_ends_is_refused():
    data = b"COPY public.t (a) FROM stdin;\nrow\n\\.\n\\! id\n"
    assert refused(data).reason == "dump_meta_command"


@pytest.mark.parametrize(
    "data",
    [
        # \restrict that is not the first meta-command, or a second one
        f"SELECT 1;\n\\restrict {DUMPKEY}\n",
        f"\\restrict {DUMPKEY}\n\\restrict {DUMPKEY}\n",
        # \unrestrict with another key, mid-dump, or without \restrict
        f"\\restrict {DUMPKEY}\n\\unrestrict other123\n",
        f"\\restrict {DUMPKEY}\n\\unrestrict {DUMPKEY}\nSELECT 1;\n",
        f"\\unrestrict {DUMPKEY}\n",
    ],
)
def test_restrict_is_first_and_unrestrict_last_with_the_same_key(data):
    assert refused(data.encode()).reason == "dump_meta_command"


@pytest.mark.parametrize(
    "data",
    [
        "COPY (SELECT 1) TO PROGRAM 'id';\n",
        "copy public.t (a) from program 'id';\n",
        "COPY public.t (a) FROM '/etc/passwd';\n",
        "COPY public.t (a)\nFROM PROGRAM 'id';\n",
        "SELECT 1; COPY public.t (a) FROM stdin;\n",
        "SELECT 1;\n  COPY public.t (a) FROM stdin;\n",
        "/* x */ COPY t TO PROGRAM 'id';\n",
        "SELECT ';'; copy (select 1) to program 'id';\n",
    ],
)
def test_a_copy_that_is_not_pg_dumps_is_refused(data):
    assert refused(data.encode()).reason == "dump_bad_copy"


def test_a_line_of_data_that_never_ends_is_passed_in_pieces():
    big = b"x" * (3 << 20)
    data = b"COPY public.t (a) FROM stdin;\n" + big + b"\n\\.\n"
    assert run(data, 1 << 20).endswith(data)


def test_an_endless_line_outside_data_is_refused(monkeypatch):
    import odoo_open_migrate.runner.dumpguard as dg

    monkeypatch.setattr(dg, "MAX_LINE", 100)
    assert refused(b"SELECT '" + b"x" * 500 + b"';\n").reason == "dump_unreadable"


def test_the_key_is_letters_and_digits():
    with pytest.raises(ValueError):
        GuardedDump(io.BytesIO(b""), "a b")


def test_the_known_limit_a_copy_after_a_semicolon_in_a_string_refuses():
    # Statements are followed by `;` without reading quotes: the strict side, never the open one.
    assert refused(b"COMMENT ON TABLE t IS 'a; copy of b';\n").reason == "dump_bad_copy"
