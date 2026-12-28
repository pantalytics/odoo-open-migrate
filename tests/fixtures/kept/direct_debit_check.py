from datetime import date

found = {m.unique_mandate_reference: m for m in env["account.banking.mandate"].search([])}
assert {k: m.state for k, m in found.items()} == {
    "RUM-1": "valid", "RUM-2": "valid", "RUM-3": "cancel", "RUM-4": "draft",
    "RUM-7": "draft", "RUM-8": "expired", "RUM-9": "draft",
}, found  # fmt: skip
one, two = found["RUM-1"], found["RUM-2"]
assert (one.partner_id.id, one.partner_bank_id.id, one.format, one.type) == (
    901, 901, "sepa_core", "recurrent")  # fmt: skip
assert one.pan_collected and one.last_debit_date == date(2026, 5, 1), "the next one is no first"
assert (two.format, two.type, two.pan_collected) == ("sepa_b2b", "oneoff", False)
assert two.pan_end_date == date(2030, 1, 1) and two.signature_date == date(2025, 2, 1)
assert not found["RUM-7"].partner_bank_id, "the account of somebody else"
assert "Signed at the counter" in "".join(one.message_ids.mapped("body"))
assert str(one.create_date) == "2025-01-02 09:00:00"
assert env["res.company"].browse(1).sepa_creditor_identifier == "NL42ZZZ123456780001"
text = " ".join(said)
for part in (
    "1 have a reference that another one has already",
    "1 have no customer that is here, or a reference",
    "2 were active without a date signed or an IBAN",
    "1 have a status we do not know",
    "its field c_how (1 filled in)",
):
    assert part in text, (part, said)
assert not env["mail.mail"].search_count([]), "no mail"
