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
