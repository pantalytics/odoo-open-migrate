import io
import re

import pytest

from odoo_open_migrate.runner import RunError, dumpguard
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


def test_a_semicolon_or_copy_inside_a_string_or_comment_is_no_statement():
    data = (
        b"COMMENT ON TABLE t IS 'a; copy of b';\n"
        b"CREATE FUNCTION f() RETURNS int AS $body$ SELECT 1; COPY x TO PROGRAM 'id'; $body$\n"
        b"  LANGUAGE sql;\n"
        b"SELECT E'it\\'s; COPY', \"a;b\" FROM t; -- ; COPY\n"
    )
    assert run(data).endswith(data)


@pytest.mark.parametrize(
    "data",
    [
        # psql reads the COPY line as part of the open comment or string: no data mode
        b"SELECT 1 /* ;\nCOPY public.t (a) FROM stdin;\n*/;\n\\! id\n",
        b"SELECT 'x;\nCOPY public.t (a) FROM stdin;\n';\n\\! id\n",
        b"SELECT $q$;\nCOPY public.t (a) FROM stdin;\n$q$;\n\\! id\n",
    ],
)
def test_a_copy_header_inside_a_comment_or_quote_does_not_open_data(data):
    assert refused(data).reason == "dump_meta_command"


def test_standard_conforming_strings_may_only_be_pg_dumps_own_line():
    assert run(b"SET standard_conforming_strings = on;\n")
    err = refused(b"SET standard_conforming_strings = off;\n")
    assert err.reason == "dump_meta_command"
    assert refused(b"SELECT set_config('standard_conforming_strings', 'off', false);\n")


EXT = "CREATE EXTENSION IF NOT EXISTS {} WITH SCHEMA {};\n"
NOTE = "COMMENT ON EXTENSION {} IS 'x';\n"


def test_the_setting_postgresql_16_does_not_know_is_taken_out():
    preamble = b"SET lock_timeout = 0;\n%sSET row_security = off;\n"
    for end in (b"\n", b"\r\n"):
        out = run(preamble % (b"SET transaction_timeout = 0;" + end))
        assert out.endswith(preamble % b"\n")


@pytest.mark.parametrize(
    "data",
    [
        b"SET transaction_timeout = 5;\n",
        b"COPY public.t (a) FROM stdin;\nSET transaction_timeout = 0;\n\\.\n",
        b"CREATE FUNCTION f() RETURNS void AS $$\nSET transaction_timeout = 0;\n$$ LANGUAGE sql;\n",
        b"COMMENT ON TABLE t IS '\nSET transaction_timeout = 0;\n';\n",
    ],
    ids=["another value", "table data", "function body", "string"],
)
def test_that_setting_anywhere_else_passes_untouched(data):
    assert run(data).endswith(data)


def guarded(data: bytes, made=frozenset()) -> bytes:
    guard, out = GuardedDump(io.BytesIO(data), KEY, made), b""
    while part := guard.read(1 << 20):
        out += part
    return out[len(f"\\restrict {KEY}\n") :]


def test_trusted_extensions_pass_and_the_owner_makes_them():
    data = (EXT.format("pg_trgm", "public") + NOTE.format("pg_trgm")).encode()
    assert guarded(data) == data
    assert guarded(EXT.format('"uuid-ossp"', "public").encode())


def test_plpgsql_and_the_admins_extensions_are_taken_out():
    data = (
        EXT.format("plpgsql", "pg_catalog")
        + NOTE.format("plpgsql")
        + EXT.format("pg_stat_statements", "public")
        + NOTE.format("pg_stat_statements")
        + "SELECT 1;\n"
    ).encode()
    assert guarded(data, frozenset({"pg_stat_statements"})) == b"\n\n\n\nSELECT 1;\n"
    assert dumpguard.wanted(io.BytesIO(data)) == {"pg_stat_statements"}


@pytest.mark.parametrize(
    "data",
    [
        EXT.format("postgres_fdw", "public"),
        EXT.format("dblink", "public"),
        EXT.format("adminpack", "pg_catalog"),
        EXT.format("postgis", "public"),
        NOTE.format("dblink"),
        "CREATE EXTENSION dblink;\n",
        "create extension if not exists dblink with schema public;\n",
        # made by the admin only when the head of the dump asked for it, in public
        EXT.format("pg_stat_statements", "public"),
        EXT.format("pg_buffercache", "other"),
    ],
)
def test_any_other_extension_is_refused(data):
    with pytest.raises(RunError) as err:
        guarded(data.encode(), frozenset({"pg_buffercache"}))
    assert err.value.reason == "extension_not_allowed"


def test_wanted_reads_only_the_head():
    data = b"CREATE TABLE t (a int);\n" + EXT.format("pg_buffercache", "public").encode()
    assert dumpguard.wanted(io.BytesIO(data)) == frozenset()


@pytest.mark.parametrize("cut", [b"plain\trow\n", b"1\tbase\n\\.\n", b"CREATE TABLE public.t"])
def test_a_dump_that_stops_halfway_is_refused(cut):
    """psql takes the end of the file for the end of a COPY and exits 0: records gone, no word."""
    data = GENUINE[: GENUINE.index(cut) + len(cut)]
    exc = refused(data)
    assert exc.reason == "dump_unreadable" and "stops halfway" in exc.detail
