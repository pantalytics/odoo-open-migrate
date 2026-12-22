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


def scan(tmp_path, *rows):
    log = tmp_path / "hop.log"
    log.write_text("\n".join(rows) + "\n")
    return logtail.scan(log)


BAD = "2026-12-22 13:00:00,000 1 ERROR work odoo.sql_db: bad query: b'%s'"
FK = 'ERROR:  update or delete on table "a" violates foreign key constraint "b" on table "c"'


def test_a_record_that_stays_because_it_is_used_is_no_error(tmp_path):
    delete = BAD % 'DELETE FROM "res_partner" WHERE id IN (32)'
    assert scan(tmp_path, delete, FK) == (0, 1, [], [])
    # The same words about anything else, or for another reason, stay errors.
    assert scan(tmp_path, BAD % "UPDATE a SET b = 1", FK)[0] == 1
    assert scan(tmp_path, delete, "ERROR:  deadlock detected")[2] == [delete]
    assert scan(tmp_path, delete)[0] == 1
    assert scan(tmp_path, delete, BAD % "SELECT 1")[0] == 2


def test_a_company_without_a_chart_is_no_error_an_unknown_chart_is(tmp_path):
    row = "2026-12-22 13:00:00,000 1 ERROR work OpenUpgrade: chart template %s unknown (x)"
    assert scan(tmp_path, row % "False")[:2] == (0, 1)
    assert scan(tmp_path, row % "nl")[:2] == (1, 0)
