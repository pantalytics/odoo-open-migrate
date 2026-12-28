"""Mandates for direct debit into Open Accounting (`pan_accounting_direct_debit`).

    the mandate                  account.banking.mandate, whole in one create(): one that was used
                                 cannot change any more. No mail, no new number
    what was collected with it   the first collection is done, and the day of the last one
    the creditor identifier      res.company

Which columns a mandate has is read by shape (shape.py): the documentation names the fields on the
screen. The status is one of its words: draft, active, revoked, closed. A mandate is only valid
here when everything a collection needs is there: else it is a draft, and the report says so.
"""

from odoo import fields
from stdnum.eu.at_02 import is_valid

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
TODAY = fields.Date.context_today(env.user)
WHAT = "Direct debit mandates"
STATE = {
    "draft": ("draft",),
    "valid": ("active", "valid"),
    "cancel": ("revoked", "cancelled", "canceled"),
    "expired": ("closed", "expired"),
}
SCHEME = {"sepa_core": ("core",), "sepa_b2b": ("b2b",)}


def creditor():
    """One identifier per company, with its check number right, or it is refused here."""
    shape = Shape("res_company", "Direct debit settings")
    name = shape.column("char", "Creditor Identifier", "Your Company Creditor Identifier",
                        "SEPA Creditor Identifier")  # fmt: skip
    wrong = 0
    for row in kept.rows("res_company") if name else ():
        company = env["res.company"].browse(row["id"]).exists()
        value = "".join(c for c in str(row.get(name) or "") if c.isalnum()).upper()
        if not company or not value or company.sepa_creditor_identifier:
            continue
        if is_valid(value):
            company.sepa_creditor_identifier = value
            kept.carried("res_company", [company.id])
        else:
            wrong += 1
    if wrong:
        kept.note(f"Creditor identifiers whose check number is wrong: {wrong}. Enter them in the "
                  "settings.")  # fmt: skip


def collected(model):
    """{mandate: (collections, day of the last)}: the payments that name it."""
    cr.execute(
        "SELECT name FROM oom_enterprise.fields WHERE model = 'account.payment' "
        "AND relation = %s AND ttype = 'many2one'",
        (model,),
    )
    names = [n for (n,) in cr.fetchall() if n in kept.columns("account_payment")]
    if len(names) != 1:
        kept.note(f"{WHAT}: which payments were collected with one is not known. Tick First "
                  "Collection Done on those that were used.")  # fmt: skip
        return {}
    of = {r["id"]: r[names[0]] for r in kept.select("account_payment", f'"{names[0]}" > 0')}
    out = {}
    for payment in env["account.payment"].browse(kept.alive("account.payment", of)):
        if payment.state in ("in_process", "paid"):
            times, last = out.get(of[payment.id], (0, None))
            out[of[payment.id]] = (times + 1, max(filter(None, (last, payment.date))))
    return out


def load_mandates():
    shape = Shape.find("account_sepa_direct_debit", "res.partner", "res.partner.bank", what=WHAT)
    if not shape:
        kept.note(f"{WHAT}: their table was not recognised. They are in the export only.")
        return
    c = shape.ask(
        customer=("many2one", (), "res.partner"),
        iban=("many2one", (), "res.partner.bank"),
        company=("many2one", (), "res.company"),
        reference=("char", ("Identifier", "Unique Mandate Reference", "Mandate Identifier"), None),
        start=("date", ("Start Date", "Date Signed"), None),
        end=("date", ("End Date",), None),
        state=("selection", ("State", "Status"), None),
        scheme=("selection", ("SDD Scheme", "Scheme"), None),
    )
    if not c["customer"] or not c["reference"]:
        return
    rows, used = kept.todo(shape.table), collected(shape.model)
    once = shape.column("boolean", "One-off Mandate", "One-off")
    shape.rest()
    partners = kept.alive("res.partner", {r[c["customer"]] for r in rows})
    ibans = kept.alive("res.partner.bank", {r.get(c["iban"]) for r in rows})
    companies = kept.alive("res.company", env["res.company"].search([]).ids)
    Mandate, new = env["account.banking.mandate"], {}
    seen = {(m.company_id.id, m.unique_mandate_reference) for m in Mandate.search([])}
    count = dict.fromkeys(NOTES, 0)
    for row in rows:
        company = row.get(c["company"])
        company = company if company in companies else min(companies)
        reference = (row[c["reference"]] or "").strip()
        if row[c["customer"]] not in partners or not 0 < len(reference) <= 35:
            count["refused"] += 1
            continue
        if (company, reference) in seen:
            count["twice"] += 1
            continue
        seen.add((company, reference))
        times, last = used.get(row["id"], (0, None))
        signed = row.get(c["start"])
        vals = {
            "unique_mandate_reference": reference,
            "partner_id": row[c["customer"]],
            "company_id": company,
            "format": one_of(row.get(c["scheme"]), SCHEME) or "sepa_core",
            "type": "oneoff" if once and row.get(once) else "recurrent",
            "signature_date": signed if signed and signed <= TODAY else False,
            "pan_end_date": row.get(c["end"]) or False,
            "pan_collected": bool(times),
            "last_debit_date": last if last and (not signed or last >= signed) else False,
        }
        if c["scheme"] and not one_of(row.get(c["scheme"]), SCHEME):
            count["scheme"] += 1
        bank = env["res.partner.bank"].browse(row[c["iban"]] if row.get(c["iban"]) in ibans else [])
        if bank.partner_id.id == vals["partner_id"] and bank.acc_type == "iban":
            vals["partner_bank_id"] = bank.id
        state = one_of(row.get(c["state"]), STATE)
        if state == "valid" and not (vals["signature_date"] and vals.get("partner_bank_id")):
            count["incomplete"] += 1
            state = "draft"
        count["state"] += state is None
        mandate = Mandate.with_company(company).create({**vals, "state": state or "draft"})
        kept.stamp(mandate, [row])
        new[row["id"]] = mandate.id
    kept.chatter(shape.model, "account.banking.mandate", new)
    kept.carried(shape.table, list(new))
    methods(new)
    for key, text in NOTES.items():
        if count[key]:
            kept.note(f"{WHAT}: {text.format(count[key])}")


NOTES = {
    "refused": "{} have no customer that is here, or a reference that is empty or longer than 35 "
    "characters. They are in the export only.",
    "twice": "{} have a reference that another one has already. They are in the export only.",
    "scheme": "{} have a scheme we do not know. They are CORE here: check them.",
    "incomplete": "{} were active without a date signed or an IBAN of the customer. They are "
    "drafts: complete them before the next collection.",
    "state": "{} have a status we do not know. They are drafts.",
}


def methods(new):
    """A customer with an active mandate is collected from, when that was not chosen yet."""
    Line, missing = env["account.payment.method.line"], 0
    for mandate in env["account.banking.mandate"].browse(new.values()):
        if mandate.state != "valid":
            continue
        partner = mandate.partner_id.with_company(mandate.company_id)
        line = Line.search([
            ("payment_method_id.code", "=", "sepa_direct_debit"), ("active", "=", True),
            ("journal_id.company_id", "=", mandate.company_id.id),
        ], limit=1)  # fmt: skip
        if not line:
            missing += 1
        elif not partner.property_inbound_payment_method_line_id:
            partner.property_inbound_payment_method_line_id = line
    if missing:
        kept.note(f"{WHAT}: {missing} customers with an active one have no payment method for it: "
                  "their company has no bank journal in euros with an IBAN.")  # fmt: skip


if kept.has("res_company"):
    creditor()
load_mandates()
