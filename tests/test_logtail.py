from odoo_open_migrate.runner import logtail


def test_redact_keeps_names_and_drops_values():
    line = """ERROR: duplicate key "res_partner_vat_uniq" value 'Acme B.V. 123' in "res.partner\""""
    out = logtail.redact(line)
    assert "res_partner_vat_uniq" in out and "res.partner" in out
    assert "Acme" not in out and "'?'" in out


def test_redact_postgres_key_detail():
    out = logtail.redact("DETAIL:  Key (vat)=(NL123456789B01) already exists.")
    assert out == "DETAIL:  Key (vat)=(?) already exists."


def test_tail_starts_just_before_the_first_error():
    rows = [f"2026-12-21 10:00:{i:02d},000 1 INFO work odoo: step {i}" for i in range(100)]
    rows[60] = "2026-12-21 10:01:00,000 1 ERROR work odoo.sql_db: bad query: 'secret value'"
    rows[80] = "2026-12-21 10:01:20,000 1 ERROR work odoo: later"
    tail = logtail.error_tail("\n".join(rows)).splitlines()
    assert len(tail) == logtail.TAIL_LINES
    assert tail[logtail.BEFORE].endswith("bad query: '?'")
    assert tail[0].endswith(f"step {60 - logtail.BEFORE}")


def test_tail_without_error_is_the_end():
    text = "\n".join(f"line {i}" for i in range(100))
    assert logtail.error_tail(text).splitlines()[-1] == "line 99"
    assert logtail.error_tail("Traceback (most recent call last):\n  boom").startswith("Traceback")


def test_error_and_warning_lines():
    text = "a 1 ERROR db x\nb 1 WARNING db y\nc 1 CRITICAL db z\nd 1 INFO db ERRORS"
    assert len(logtail.error_lines(text)) == 2
    assert len(logtail.warning_lines(text)) == 1


def test_redact_not_null_violation():
    lines = [
        'ERROR:  null value in column "vat" of relation "res_partner" violates not-null constraint',
        "DETAIL:  Failing row contains (7, Acme BV, null, t, 2026-12-21 10:00:00).",
        "2026-12-21 10:00:00,000 1 ERROR work odoo.sql_db: bad query ... "
        "Failing row contains (7, Acme (NL) BV, null).",
    ]
    out = [logtail.redact(line) for line in lines]
    assert '"vat"' in out[0] and '"res_partner"' in out[0]
    assert out[1] == "DETAIL:  ?"
    assert out[2].endswith("Failing row contains (?).")
    assert not any("Acme" in line for line in out)


def test_redact_detail_keeps_only_the_key_columns():
    out = logtail.redact(
        'DETAIL:  Key (partner_id)=(Acme 42) is not present in table "res_partner".'
    )
    assert out == 'DETAIL:  Key (partner_id)=(?) is not present in table "res_partner".'
    out = logtail.redact("DETAIL:  Key (lower(name::text))=(acme (x)) already exists.")
    assert out == "DETAIL:  Key (lower(name::text))=(?) already exists."
    assert logtail.redact("DETAIL:  The row was 'Acme' and more") == "DETAIL:  ?"


def test_redact_odoo_validation_error():
    line = (
        "2026-12-21 10:00:00,000 1 ERROR work odoo.http: odoo.exceptions.ValidationError: "
        "The VAT number 'NL123B01' of 'Acme BV' is not valid for field 'vat' on 'res.partner' "
        "and 'Smith' or 'acme_bv.x'"
    )
    out = logtail.redact(line)
    assert "NL123B01" not in out and "Acme" not in out and "Smith" not in out
    assert "'vat'" in out and "'res.partner'" in out and "'acme_bv.x'" in out


def test_error_tail_file_reads_from_an_offset(tmp_path):
    log = tmp_path / "hop.log"
    log.write_text("x 1 ERROR db old\n" + "\n".join(f"line {i}" for i in range(50)))
    offset = len("x 1 ERROR db old\n")
    tail = logtail.error_tail_file(log, offset).splitlines()
    assert tail[0] == "line 10" and tail[-1] == "line 49"


def test_tail_reads_backwards(tmp_path, monkeypatch):
    log = tmp_path / "big.log"
    log.write_text("".join(f"row {i}\n" for i in range(50_000)))
    monkeypatch.setattr(logtail, "BLOCK", 1024)
    assert logtail.tail(log, 3) == ["row 49997", "row 49998", "row 49999"]
    assert logtail.tail(log, 0) == []
    small = tmp_path / "small.log"
    small.write_text("a\nb")
    assert logtail.tail(small, 10) == ["a", "b"]


REFUSED = """2026-12-22 12:00:00,000 1 ERROR work odoo.sql_db: bad query: \
DELETE FROM "res_partner" WHERE id IN (31)
ERROR: update or delete on table "res_partner" violates foreign key constraint "x" on table "y"
DETAIL:  Key (id)=(31) is still referenced from table "y".
"""
KEPT = (
    "2026-12-22 12:00:00,001 1 WARNING work odoo.addons.openupgrade_framework: Could not delete "
    "obsolete record with ids [31] of model res.partner: update or delete on table\n"
)


def _scan(tmp_path, text):
    log = tmp_path / "16.0-17.0.log"
    log.write_text(text)
    return logtail.scan(log)


def test_an_obsolete_record_openupgrade_kept_is_no_error(tmp_path):
    errors, warnings, first, _own, kept = _scan(tmp_path, REFUSED + KEPT)
    assert (errors, warnings, first, kept) == (0, 1, [], 1)
    as_bytes = REFUSED.replace("DELETE", "b'DELETE").replace("(31)\n", "(31)'\n")
    assert "b'DELETE" in as_bytes
    assert _scan(tmp_path, as_bytes + KEPT)[::4] == (0, 1)


def test_a_refused_delete_without_that_word_stays_an_error(tmp_path):
    other = KEPT.replace("[31]", "[32]")
    model = KEPT.replace("res.partner:", "res.users:")
    for text in (REFUSED, REFUSED + other, REFUSED + model, REFUSED + REFUSED + other):
        errors, _warnings, first, _own, kept = _scan(tmp_path, text)
        assert errors == text.count(" ERROR ") == len(first) and kept == 0
    errors, _warnings, _first, _own, kept = _scan(tmp_path, REFUSED + REFUSED + KEPT)
    assert (errors, kept) == (1, 1)


def test_a_company_without_a_chart_is_no_error_an_unknown_chart_is(tmp_path):
    row = "2026-12-22 13:00:00,000 1 ERROR work OpenUpgrade: chart template %s unknown (x)\n"
    assert _scan(tmp_path, row % "False")[:2] == (0, 1)
    assert _scan(tmp_path, row % "nl")[:2] == (1, 0)


def test_an_app_that_waits_for_its_code_is_an_error_after_the_last_hop_only(tmp_path):
    log = tmp_path / "17.0-18.0.log"
    log.write_text(
        "2026-12-22 13:00:00,000 1 ERROR work odoo.modules.loading: Some modules have "
        "inconsistent states, some dependencies may be missing: ['x_app']\n"
    )
    assert logtail.scan(log, last=False)[:2] == (0, 1)
    assert logtail.scan(log)[:2] == (1, 0)


def test_errors_while_enterprise_is_taken_off_are_warnings_those_after_it_are_not(tmp_path):
    log = tmp_path / "enterprise-community.log"
    missing = "2026-01-01 1 ERROR work odoo.modules.loading: Some modules are not loaded: ['sign']"
    out = ["=== oom: Enterprise's screens and rights", missing, "=== oom: hop done"]
    log.write_text("\n".join(out))
    assert logtail.scan(log)[:2] == (0, 1)
    log.write_text("\n".join([*out, missing]))
    assert logtail.scan(log)[:2] == (1, 1)


def test_enterprise_without_its_code_is_no_error_before_it_is_off_only(tmp_path):
    row = "2026-01-01 1 ERROR work odoo.modules.loading: Some modules are not loaded, x: ['sign']"
    for name, found in ((logtail.STRIP_LOG, (0, 1)), ("18.0-19.0.log", (1, 0))):
        (tmp_path / name).write_text(row)
        assert logtail.scan(tmp_path / name, last=False)[:2] == found


def test_an_app_without_code_counts_once_the_code_is_there(tmp_path):
    """A job without a version hop takes left-out apps off without the code of the others:
    Odoo says so then, and that is right. At the load every app has its code."""
    row = (
        "2026-12-23 14:02:13,161 1 ERROR work odoo.modules.loading: Some modules are not loaded, "
        "some dependencies or manifest may be missing: ['x_gone']\n"
    )
    path = tmp_path / logtail.SAME_LOG
    path.write_text(f"=== oom: pre fix a1 (uninstall)\n{row}=== oom: load the database\n")
    assert logtail.scan(path)[:2] == (0, 1)
    path.write_text(f"=== oom: pre fix a1 (uninstall)\n=== oom: load the database\n{row}")
    assert logtail.scan(path)[:2] == (1, 0)


MERGE = """2026-12-23 22:42:52,595 1 ERROR work odoo.sql_db: bad query: UPDATE "res_groups_users_rel"
                SET "gid" = 125
                WHERE "gid" in (31)
ERROR: {why}
DETAIL:  Key (gid, uid)=(125, 6) already exists.
2026-12-23 22:42:52,595 1 ERROR work OpenUpgrade: Error after 0:00:00 running UPDATE "res_groups_users_rel"
"""  # noqa: E501


def test_a_link_that_was_there_already_when_two_records_become_one_is_no_error(tmp_path):
    log = tmp_path / "16.0-17.0.log"
    twice = 'duplicate key value violates unique constraint "res_groups_users_rel_pkey"'
    log.write_text(MERGE.format(why=twice))
    assert logtail.scan(log)[:2] == (0, 2)
    log.write_text(MERGE.format(why="permission denied for table res_groups_users_rel"))
    assert logtail.scan(log)[:2] == (2, 0)


def test_an_update_refused_at_the_end_of_the_log_is_an_error(tmp_path):
    log = tmp_path / "16.0-17.0.log"
    log.write_text(MERGE.splitlines()[0])
    assert logtail.scan(log)[0] == 1


def test_advice_to_the_writer_of_a_script_is_a_warning(tmp_path):
    log = tmp_path / "18.0-19.0.log"
    log.write_text(
        "2026-12-23 22:56:43,750 1 ERROR work OpenUpgrade: map_values is called with the same "
        "value for source and old columns : badge_format. Please copy this column.\n"
    )
    assert logtail.scan(log)[:2] == (0, 1)
