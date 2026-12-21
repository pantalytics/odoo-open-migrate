import pytest

from odoo_open_migrate.runner import RunError, readonly


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "  select id from res_partner;",
        "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
        "SELECT ';' AS semi, 'it''s' AS q",
        'SELECT 1 AS "odd;name"',
        "SELECT $$ ; DROP TABLE x $$ AS body",
        "SELECT $t$ ; $t$",
        "SELECT E'a\\'; b' AS s",
        "-- a comment; with a semicolon\nSELECT 1",
        "/* DELETE; /* nested */ */ SELECT 1",
        "SELECT 1;;  ",
    ],
)
def test_allowed(sql):
    assert readonly.check(sql).lower().lstrip().startswith(("select", "with"))


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM res_partner",
        "UPDATE res_partner SET name = 'x'",
        "SELECT 1; DELETE FROM res_partner",
        "SELECT 1; SELECT 2",
        "INSERT INTO x VALUES (1)",
        "COPY res_partner TO '/tmp/x'",
        "SET transaction_read_only = off",
        "BEGIN; SELECT 1",
        "",
        "-- only a comment",
        "SELECT 'unclosed",
        "SELECT $$ unclosed",
        "/* unclosed SELECT 1",
        "EXPLAIN ANALYZE DELETE FROM x",
    ],
)
def test_refused(sql):
    with pytest.raises(RunError) as err:
        readonly.check(sql)
    assert err.value.reason == "not_read_only"


def test_comments_are_dropped_and_semicolon_cut():
    assert readonly.check("SELECT 1 -- x\n;") == "SELECT 1"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 \\! id",
        "\\! id",
        "SELECT 1; \\c postgres",
        "SELECT 1 \\o /tmp/out",
        "SELECT 'DROP TABLE x' \\gexec",
        "SELECT 1 \\g /tmp/out",
        "SELECT 1 -- \\! id",
        "SELECT 1 /* \\! id */",
    ],
)
def test_psql_meta_commands_are_refused(sql):
    with pytest.raises(RunError) as err:
        readonly.check(sql)
    assert err.value.reason == "not_read_only"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT '\\! id' AS s",
        "SELECT E'a\\nb' AS s",
        'SELECT 1 AS "a\\b"',
        "SELECT $$ \\gexec $$ AS s",
    ],
)
def test_a_backslash_in_a_literal_passes(sql):
    assert readonly.check(sql) == sql


PAYLOAD = (
    "SELECT name'\\') AS a) AS oom_r; SET default_transaction_read_only TO off; "
    "COMMIT; DROP TABLE res_partner; SELECT ('x"
)


@pytest.mark.parametrize("prefix", ["name", "date", "time", "type", "a_e", "x$e"])
def test_a_word_ending_in_e_does_not_open_an_escape_string(prefix):
    # name'\' is a typed literal holding one backslash, not E'\'' ...
    parts = readonly.sqltext.split(f"SELECT {prefix}'\\' AS a")
    assert ("literal", "'\\'") in parts


def test_the_typed_literal_payload_is_refused():
    with pytest.raises(RunError) as err:
        readonly.check(PAYLOAD)
    assert err.value.reason == "not_read_only"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 FROM x WHERE false SET",
        "SELECT commit FROM x",
        "WITH a AS (SELECT 1) SELECT * FROM a, LATERAL (SELECT 1) b LOCK",
        "SELECT 1 /* x */ COPY",
        "SELECT pg_sleep(1) DO",
        "SELECT 1 END",
        "SELECT CASE WHEN true THEN 1 END END",
    ],
)
def test_statement_words_in_the_code_are_refused(sql):
    with pytest.raises(RunError) as err:
        readonly.check(sql)
    assert err.value.reason == "not_read_only"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CASE WHEN a THEN 1 ELSE 2 END AS x FROM t",
        "SELECT 'SET x' AS s, \"commit\" FROM t",
        "SELECT date_start, end_date, settings, offset_x FROM t",
        "SELECT E'\\'' AS q",
        "SELECT e'\\'' AS q",
    ],
)
def test_the_statement_words_wall_leaves_selects_alone(sql):
    assert readonly.check(sql) == sql


def test_a_line_comment_ends_at_a_carriage_return():
    parts = readonly.sqltext.split("SELECT 1 --x\rCOPY")
    assert parts[-1] == ("code", "\rCOPY")
