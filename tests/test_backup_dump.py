"""Backups without manifest.json, read from dump.sql (Cloudpepper's download).

The fixture is built the way Cloudpepper's 19.0 Community download was
measured (docs/spikes/backup_formats.md): dump.sql and filestore/, no
manifest.json, COPY blocks of other tables around the module table, and a
module table with columns of the host's own. Made-up data only.
"""

import io
import zipfile

import pytest

from odoo_open_migrate import backup_dump
from odoo_open_migrate.backup import COMMUNITY, ENTERPRISE, Refused, read
from odoo_open_migrate.backup_dump import installed_modules, unescape

# The module table's columns in a shuffled order, with two of the host's own.
COLUMNS = [
    "id",
    "x_host_note",
    "state",
    "create_uid",
    "latest_version",
    "author",
    "name",
    "x_host_flag",
    "shortdesc",
]

COMMUNITY_ROWS = [
    {"name": "base", "state": "installed", "latest_version": "19.0.1.3"},
    {"name": "web", "state": "installed", "latest_version": "19.0.1.0"},
    {"name": "sale_management", "state": "installed", "latest_version": "19.0.1.0"},
    {"name": "account", "state": "installed", "latest_version": "19.0.1.4"},
    {"name": "crm", "state": "uninstalled", "latest_version": None},
    {"name": "stock", "state": "to install", "latest_version": None},
]


def row(values: dict, columns=COLUMNS) -> str:
    defaults = {
        "id": "1",
        "x_host_note": "a note\\twith a tab, a back\\\\slash and \\303\\251",
        "create_uid": "\\N",
        "author": "Odoo S.A.",
        "x_host_flag": "t",
        "shortdesc": '{"en_US": "Line one\\nline two"}',
    }
    out = []
    for col in columns:
        value = values.get(col, defaults.get(col))
        out.append("\\N" if value is None else value)
    return "\t".join(out)


def dump_sql(rows=COMMUNITY_ROWS, *, columns=COLUMNS, module_table=True, filler=0) -> str:
    lines = [
        "--",
        "-- PostgreSQL database dump",
        "--",
        "SET client_encoding = 'UTF8';",
        "CREATE TABLE public.ir_module_module (id integer NOT NULL);",
        "COPY public.ir_attachment (id, name, db_datas) FROM stdin;",
        "1\tlogo.png\t\\\\x89504e47",
        "\\.",
        "COPY public.ir_model_data (id, module, name) FROM stdin;",
    ]
    lines += [f"{i}\tdemo_{i}\trecord_{i}" for i in range(filler)]
    lines.append("\\.")
    if module_table:
        lines.append(f"COPY public.ir_module_module ({', '.join(columns)}) FROM stdin;")
        lines += [row(r, columns) for r in rows]
        lines.append("\\.")
    lines += [
        "COPY public.res_partner (id, name) FROM stdin;",
        "1\tDemo Company",
        "\\.",
        "ALTER TABLE ONLY public.ir_module_module ADD CONSTRAINT pk PRIMARY KEY (id);",
    ]
    return "\n".join(lines) + "\n"


@pytest.fixture
def cloudpepper_zip(tmp_path):
    def make(sql: str | bytes | None = None, *, filestore=True):
        path = tmp_path / "backup.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("dump.sql", dump_sql() if sql is None else sql)
            if filestore:
                zf.writestr("filestore/ab/ab12cd", b"demo attachment")
                zf.writestr("filestore/cd/cd34ef", b"another")
        return path

    return make


def test_a_19_community_backup_without_manifest_is_read(cloudpepper_zip):
    backup = read(cloudpepper_zip())
    assert (backup.major, backup.minor, backup.saas) == (19, 0, False)
    assert backup.series == "19.0"
    assert backup.version == "19.0"
    assert backup.edition == COMMUNITY
    assert backup.has_filestore
    assert backup.modules == {
        "base": "19.0.1.3",
        "web": "19.0.1.0",
        "sale_management": "19.0.1.0",
        "account": "19.0.1.4",
    }


def test_enterprise_is_read_from_web_enterprise(cloudpepper_zip):
    rows = [
        *COMMUNITY_ROWS,
        {"name": "web_enterprise", "state": "installed", "latest_version": "19.0.1.0"},
    ]
    assert read(cloudpepper_zip(dump_sql(rows))).edition == ENTERPRISE


def test_columns_are_found_by_name_in_any_order(cloudpepper_zip):
    columns = list(reversed(COLUMNS))
    backup = read(cloudpepper_zip(dump_sql(columns=columns)))
    assert backup.modules["base"] == "19.0.1.3"
    assert "crm" not in backup.modules


def test_an_older_series_reads_its_version_from_base(cloudpepper_zip):
    rows = [
        {"name": "base", "state": "installed", "latest_version": "16.0.1.3"},
        {"name": "account", "state": "installed", "latest_version": "16.0.1.2"},
    ]
    backup = read(cloudpepper_zip(dump_sql(rows)))
    assert backup.series == "16.0"
    assert backup.modules == {"base": "16.0.1.3", "account": "16.0.1.2"}


def test_a_saas_series_is_read_from_base(cloudpepper_zip):
    rows = [{"name": "base", "state": "installed", "latest_version": "saas~17.2.1.3"}]
    backup = read(cloudpepper_zip(dump_sql(rows)))
    assert (backup.major, backup.minor, backup.saas) == (17, 2, True)


def test_no_filestore_is_read_not_refused(cloudpepper_zip):
    assert read(cloudpepper_zip(filestore=False)).has_filestore is False


def test_escapes_in_copy_text_format():
    assert unescape(b"\\N") is None
    assert unescape(b"a\\tb\\nc\\\\d") == "a\tb\nc\\d"
    assert unescape(b"\\303\\251t\\xc3\\xa9") == "\u00e9t\u00e9"
    assert unescape(b"\\x41\\q") == "Aq"
    assert unescape(b"plain") == "plain"


def test_a_long_dump_is_read_as_a_stream(cloudpepper_zip):
    backup = read(cloudpepper_zip(dump_sql(filler=200_000)))
    assert backup.modules["account"] == "19.0.1.4"


def test_reading_stops_at_the_end_of_the_module_table():
    sql = dump_sql().encode()
    end = sql.index(b"COPY public.res_partner")
    stream = io.BufferedReader(io.BytesIO(sql + b"\x00" * 100))
    modules = installed_modules(stream, "The file")
    assert modules["base"] == "19.0.1.3"
    assert stream.tell() <= end


def test_an_over_long_line_elsewhere_is_skipped(cloudpepper_zip, monkeypatch):
    monkeypatch.setattr(backup_dump, "MAX_LINE", 300)
    sql = dump_sql().replace("logo.png", "x" * 1000)
    assert read(cloudpepper_zip(sql)).modules["base"] == "19.0.1.3"


def test_an_over_long_line_in_the_module_table_is_refused(cloudpepper_zip, monkeypatch):
    monkeypatch.setattr(backup_dump, "MAX_LINE", 400)
    rows = [*COMMUNITY_ROWS, {"name": "web", "state": "installed", "shortdesc": "y" * 1000}]
    with pytest.raises(Refused) as exc:
        read(cloudpepper_zip(dump_sql(rows)))
    assert exc.value.reason == "dump_unreadable"


def _bad_name_rows():
    return [*COMMUNITY_ROWS, {"name": "../x", "state": "installed", "latest_version": "1"}]


def _many_rows():
    return [
        {"name": f"m{i}", "state": "installed", "latest_version": "19.0.1.0"} for i in range(5001)
    ]


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        (dump_sql(module_table=False), "no_manifest"),
        (
            dump_sql([{"name": "base", "state": "uninstalled", "latest_version": None}]),
            "no_modules",
        ),
        (
            dump_sql([{"name": "web", "state": "installed", "latest_version": "19.0.1.0"}]),
            "version_unknown",
        ),
        (
            dump_sql([{"name": "base", "state": "installed", "latest_version": "unknown"}]),
            "version_unknown",
        ),
        (dump_sql(columns=[c for c in COLUMNS if c != "state"]), "dump_unreadable"),
        (
            dump_sql().replace("ALTER TABLE", "").split("\\.\nCOPY public.res_partner")[0],
            "dump_unreadable",
        ),
        (dump_sql(_bad_name_rows()), "bad_module_name"),
        (dump_sql(_many_rows()), "too_many_modules"),
        (b"PGDMP\x01\x0e\x00custom format", "dump_custom_format"),
        (dump_sql().replace("\tsale_management\t", "\t\\377\\376\t"), "dump_unreadable"),
    ],
    ids=[
        "no_module_table",
        "base_not_installed",
        "no_base",
        "base_version_unreadable",
        "no_state_column",
        "unterminated",
        "bad_name",
        "too_many",
        "custom_format",
        "not_utf8",
    ],
)
def test_refusals(cloudpepper_zip, sql, reason):
    with pytest.raises(Refused) as exc:
        read(cloudpepper_zip(sql))
    assert exc.value.reason == reason


def test_a_row_that_does_not_fit_its_header_is_refused(cloudpepper_zip):
    sql = dump_sql().replace("\tOdoo S.A.\t", "\tOdoo S.A.\textra\t", 1)
    with pytest.raises(Refused) as exc:
        read(cloudpepper_zip(sql))
    assert exc.value.reason == "dump_unreadable"


def test_no_manifest_and_no_dump_is_still_no_manifest(make_zip):
    with pytest.raises(Refused) as exc:
        read(make_zip(manifest=None, dump=False), "notes.zip")
    assert exc.value.reason == "no_manifest"
    assert exc.value.detail == "The file notes.zip has no manifest.json at its top"


def test_the_module_table_is_found_far_into_a_large_dump():
    import odoo_open_migrate.backup_dump as bd

    head = b"COPY public.ir_attachment (id, datas) FROM stdin;\n"
    big = head + (b"1\t" + b"x" * 1000 + b"\n") * 3000 + b"\\.\n"
    table = (
        b"COPY public.ir_module_module (name, state, latest_version) FROM stdin;\n"
        b"base\tinstalled\t18.0.1.3\n\\.\n"
    )
    assert bd.installed_modules(io.BytesIO(big + table), "The file") == {"base": "18.0.1.3"}


def test_a_scan_that_takes_too_long_is_named(monkeypatch):
    import odoo_open_migrate.backup_dump as bd

    monkeypatch.setattr(bd, "MAX_SCAN_SECONDS", -1)
    with pytest.raises(bd.Refused) as err:
        bd.installed_modules(io.BytesIO(b"-- x\n" * 10), "The file")
    assert err.value.reason == "dump_unreadable" and "not found within" in err.value.detail
