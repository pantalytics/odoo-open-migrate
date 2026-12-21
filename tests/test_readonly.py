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
