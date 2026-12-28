"""Sign (Enterprise) to OCA sign_oca with our pan_sign on it.

A signed document is evidence. Its PDF and its certificate come along as the files they were,
byte for byte: never read and written again, only filed under the new request.

Where it goes:
- `sign_request` to `sign.oca.request`: name, record, message, tags, dates, chatter, followers.
  Signed stays signed, with the signed PDF as its document and every file of it (the PDF, the
  certificate) as an attachment. Cancelled and expired become cancelled. One that still waited
  for a signature becomes a draft with the original PDF: nobody is mailed, nothing can be
  signed by an old link; press Send to ask again. Every request is marked `pan_imported`.
- `sign_request_item` to its signers: contact, role, moment of signing, address, how identified.
- `sign_log` to `sign.oca.request.log`, with time, IP, place and the old hash.
- `sign_template`, its documents (one PDF per template here, so more are put after each other),
  `sign_item` and `sign_item_role` to `sign.oca.template`, its fields and `sign.oca.role`.
- `sign_template_tag` to `pan.sign.tag`. A template is only for the people it was for; when
  that cannot be told, for its responsible.
sign_oca's own hash chain stays empty on old signatures. Rights: who had Sign's gets the same.

Not carried: requests by public link (they have no signer), the separate values and signature
images signers filled in (they are in the signed PDF) and the mail subject. What a role asks
before signing, who got a copy and the page to go to after it: sign_more.py.
"""
# fmt: off

import base64
from collections import Counter
from datetime import datetime, time

from odoo import Command
from odoo.addons.pan_sign.models.pdf_pages import page_count, sha256
from odoo.fields import Date
from odoo.tools.pdf import merge_pdf

BATCH = 1000
STATE = {"signed": "2_signed", "sent": "1_draft"}
ACTION = {"create": "create", "open": "view", "save": "pan_saved", "sign": "sign",
          "refuse": "pan_refused", "cancel": "cancel"}
FIELD = {"signature": "signature", "initial": "pan_initial", "stamp": "pan_stamp",
         "checkbox": "check", "textarea": "pan_textarea", "radio": "pan_radio",
         "selection": "pan_selection", "strikethrough": "pan_strikethrough"}
KNOWN = {"name": "sign_oca.sign_field_name", "email": "sign_oca.sign_field_email",
         "phone": "sign_oca.sign_field_phone", "signing_date": "pan_sign.sign_field_date"}
KIND = {"signature": "sign_oca.sign_field_signature", "check": "sign_oca.sign_field_check",
        "text": "sign_oca.sign_field_text"}
KIND |= {k: "pan_sign.sign_field_" + k[4:] for k in FIELD.values() if k[:4] == "pan_"}
RIGHTS = {"sign.group_sign_user": "sign_oca.sign_oca_group_user",
          "sign.group_sign_manager": "sign_oca.sign_oca_group_admin"}

env = env(
    context=dict(
        env.context, lang="en_US", active_test=False, tracking_disable=True, mail_notrack=True,
        mail_create_nolog=True, mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True,
    )
)
cr = env.cr
seen = Counter()  # what the notes count
fresh = {}  # attachments with a field of their own: {(model, id): attachment id}


def pairs(table, left):
    """A many2many as {left id: [other ids]}; the other column is the one that is left."""
    return kept.pairs(table, left, min(kept.columns(table) - {left})) if kept.has(table) else {}


def grouped(rows, key):
    out = {}
    for row in rows:
        out.setdefault(row.get(key), []).append(row)
    return out


ATTACHMENT = [f.name for f in env["ir.attachment"]._fields.values()
              if f.store and f.column_type and f.name != "id"]


def place(attachment, model, res_id, field=None, name=None):
    """File an attachment under a record. One that was Sign's own, or nobody's, is moved; for
    any other a second row points to the same file. The content is never touched."""
    cr.execute(
        "UPDATE ir_attachment SET res_model = %s, res_id = %s, res_field = %s, public = false, "
        "access_token = NULL, name = coalesce(%s, name) WHERE id = %s AND (res_model IS NULL "
        "OR res_model LIKE 'oom:sign.%%' OR res_model LIKE 'sign.%%' "
        "AND res_model NOT LIKE 'sign.oca.%%')",
        (model, res_id, field, name, attachment))
    if cr.rowcount:
        return attachment
    columns = {"res_model": "%(m)s", "res_id": "%(i)s", "res_field": "%(f)s", "public": "false",
               "access_token": "NULL", "name": "coalesce(%(n)s, name)"}
    cr.execute(
        f"INSERT INTO ir_attachment ({', '.join(ATTACHMENT)}) "
        f"SELECT {', '.join(columns.get(c, c) for c in ATTACHMENT)} FROM ir_attachment "
        "WHERE id = %(a)s RETURNING id",
        {"m": model, "i": res_id, "f": field, "n": name, "a": attachment})
    found = cr.fetchone()
    return found and found[0]


def attachments(where, params):
    cr.execute("SELECT id, name, checksum, res_id FROM ir_attachment WHERE " + where
               + " ORDER BY id", params)
    return [dict(zip(("id", "name", "checksum", "res_id"), v, strict=True)) for v in cr.fetchall()]


class Users:
    def __init__(self):
        users = env["res.users"].search([])
        self.partner = {u.id: u.partner_id.id for u in users}
        self.company = {u.id: u.company_id.id for u in users}
        self.internal = set(users.filtered(lambda u: not u.share).ids)
        self.active = set(users.filtered("active").ids) & self.internal

    def responsible(self, *uids):
        return next((u for u in uids if u in self.internal and u != 1), 1)


users = Users()


def load_tags():
    Tag, rows = env["pan.sign.tag"], kept.rows("sign_template_tag")
    have = {t.name: t.id for t in Tag.search([])}
    out = {}
    for row in rows:
        name = kept.text(row["name"])
        if name not in have:
            tag = Tag.create({"name": name, "color": row.get("color") or 0})
            kept.translate(tag, "name", row["name"])
            have[name] = tag.id
        out[row["id"]] = have[name]
    kept.carried("sign_template_tag", out)
    return out


def load_roles():
    """Roles by name. A new one asks for its person each time."""
    Role = env["sign.oca.role"]
    have = {r.name: r.id for r in Role.search([])}
    out = {}
    for row in kept.rows("sign_item_role"):
        name = kept.text(row["name"]) or "Signer"
        if name not in have:
            have[name] = Role.create({"name": name}).id
        out[row["id"]] = have[name]
    kept.carried("sign_item_role", out)
    return out


def load_fields():
    """{old item type: (field, its placeholder)}"""
    Field = env["sign.oca.field"]
    have = {(f.name, f.field_type): f for f in Field.search([])}
    out = {}
    for row in kept.rows("sign_item_type"):
        kind, name = row.get("item_type") or row.get("type"), kept.text(row["name"]) or "Text"
        auto = row.get("auto_field") or ("signing_date" if name == "Date" else None)
        sort = FIELD.get(kind, "text")
        if sort == "text" and auto in KNOWN:
            field = env.ref(KNOWN[auto])
        elif (name, sort) in have:
            field = have[name, sort]
        elif sort != "text" or name == "Text":
            field = env.ref(KIND[sort])
        else:
            field = have[name, sort] = Field.create({"name": name, "field_type": sort})
        out[row["id"]] = (field, kept.text(row.get("placeholder")))
    kept.carried("sign_item_type", out)
    return out


def radio_sets(items):
    """{old field: its set}, of the buttons that are one choice together: two or more."""
    cr.execute(f"SELECT name FROM {kept.SCHEMA}.fields WHERE model = 'sign.item' "
               "AND ttype = 'many2one' AND relation LIKE 'sign.item.radio%%'")
    names = [n for (n,) in cr.fetchall()]
    sets = grouped([i for i in items if i.get(names[0])], names[0]) if len(names) == 1 else {}
    return {i["id"]: f"radio-{n}" for n, some in sets.items() if len(some) > 1 for i in some}


class Templates:
    """The templates, their PDF and their fields."""

    def __init__(self, roles, tags):
        self.roles, self.tags, self.kinds = roles, tags, load_fields()
        self.documents = grouped(kept.rows("sign_document"), "template_id")
        for rows in self.documents.values():
            rows.sort(key=lambda r: (r.get("sequence") or 0, r["id"]))
        items = kept.rows("sign_item")
        self.by_document = grouped(items, "document_id") if self.documents else {}
        self.by_template = grouped(items, "template_id")
        self.options = pairs("sign_item_option_rel", "sign_item_id")
        self.words = {r["id"]: kept.text(r["value"]) for r in kept.rows("sign_item_option")}
        self.sets = radio_sets(items)
        self.made, self.pdf = {}, {}

    def files(self, row):
        """[(old attachment, its fields)] in order."""
        if self.documents:
            return [(d["attachment_id"], self.by_document.get(d["id"], []))
                    for d in self.documents.get(row["id"], []) if d.get("attachment_id")]
        fields = self.by_template.get(row["id"], [])
        return [(row["attachment_id"], fields)] if row.get("attachment_id") else []

    def field_vals(self, item, offset):
        field, hint = self.kinds.get(item.get("type_id")) or (env.ref(KIND["text"]), "")
        words = [str(self.words[o]) for o in self.options.get(item["id"], []) if o in self.words]
        name, group = kept.text(item.get("name")), self.sets.get(item["id"])
        if field.field_type == "pan_radio" and not group:  # one field that held all the choices
            field = env.ref(KIND["pan_selection"])
        if field.field_type == "pan_selection" and not words:
            field, seen["choice"] = env.ref(KIND["text"]), seen["choice"] + 1
        chooses = field.field_type == "pan_selection"
        return {
            "field_id": field.id, "role_id": self.roles.get(item.get("responsible_id"), False),
            "required": bool(item.get("required")), "page": (item.get("page") or 1) + offset,
            "position_x": (item.get("posX") or 0) * 100, "width": (item.get("width") or 0) * 100,
            "position_y": (item.get("posY") or 0) * 100, "height": (item.get("height") or 0) * 100,
            "placeholder": " / ".join([] if chooses else words) or name or hint or False,
            "pan_options": "\n".join(words) if chooses else False, "pan_group": group,
        }

    def load(self):
        rows = kept.todo("sign_template")
        people = pairs("sign_template_authorized_users_rel", "sign_template_id")
        groups = pairs("res_groups_sign_template_rel", "sign_template_id")
        tagged = pairs("sign_template_sign_template_tag_rel", "sign_template_id")
        alive = kept.alive("res.groups", {g for ids in groups.values() for g in ids})
        models = kept.alive("ir.model", {r.get("model_id") for r in rows})
        for i in range(0, len(rows), BATCH):
            batch, vals_list, files = [], [], []
            for row in rows[i:i + BATCH]:
                found = self.files(row)
                if not found:
                    seen["no_pdf"] += 1
                    continue
                owner = users.responsible(row.get("user_id"), row.get("create_uid"))
                allowed = {u for u in people.get(row["id"], []) if u in users.internal} | {owner}
                data, items, offset = None, [], 0
                if len(found) > 1:
                    pdfs = [env["ir.attachment"].browse(a).raw for a, _items in found]
                    data = merge_pdf(pdfs)
                    seen["merged"] += 1
                for n, (_attachment, fields) in enumerate(found):
                    items += [Command.create(self.field_vals(f, offset)) for f in fields]
                    offset += page_count(pdfs[n]) if data else 0
                name = kept.text(row.get("name")) or "Template"
                days = row.get("signature_request_validity") or 0
                vals_list.append({
                    "name": name, "active": row.get("active") is not False, "item_ids": items,
                    "filename": name if name.lower().endswith(".pdf") else f"{name}.pdf",
                    "model_id": row.get("model_id") if row.get("model_id") in models else False,
                    "pan_user_id": owner, "pan_user_ids": [Command.set(sorted(allowed))],
                    "pan_group_ids": [Command.set([g for g in groups.get(row["id"], [])
                                                   if g in alive])],
                    "pan_tag_ids": [Command.set([self.tags[t] for t in tagged.get(row["id"], [])
                                                 if t in self.tags])],
                    "pan_message": row.get("message") or False, "pan_valid_days": max(days, 0),
                    **({"data": base64.b64encode(data)} if data else {}),
                })
                batch.append(row)
                files.append(None if data else found[0][0])
            made = env["sign.oca.template"].create(vals_list)
            kept.stamp(made, batch)
            for template, attachment in zip(made, files, strict=True):
                if attachment:
                    place(attachment, "sign.oca.template", template.id, "data")
            self.made.update({r["id"]: t.id for r, t in zip(batch, made, strict=True)})
        cr.execute("SELECT res_id, id FROM ir_attachment WHERE res_model = 'sign.oca.template' "
                   "AND res_field = 'data'")
        self.pdf = dict(cr.fetchall())
        kept.chatter("sign.template", "sign.oca.template", self.made)
        kept.carried("sign_template", self.made)
        documents = [d for t in self.made for d in self.documents.get(t, [])]
        kept.carried("sign_document", [d["id"] for d in documents])
        lost = {f["id"] for d in documents for f in self.by_document.get(d["id"], [])}
        lost |= {f["id"] for t in self.made for f in self.by_template.get(t, [])}
        kept.carried("sign_item", lost)
        kept.carried("sign_item_option", self.words)


def signed_files(rows):
    """{old request: [attachments]}: the signed PDFs first, then the certificate and the rest."""
    ids = [r["id"] for r in rows]
    if not ids:
        return {}
    out = {i: [] for i in ids}
    documents = {d["id"]: d["sign_request_id"] for d in kept.rows("sign_completed_document")}
    wanted = {d: r for d, r in documents.items() if r in out}
    for a in attachments("res_model IN ('oom:sign.completed.document', 'sign.completed.document') "
                         "AND res_field = 'file' AND res_id = ANY(%s)", (list(wanted),)):
        out[wanted[a["res_id"]]].append(a)
    for a in attachments("res_model IN ('oom:sign.request', 'sign.request') "
                         "AND res_field = 'completed_document' AND res_id = ANY(%s)", (ids,)):
        out[a["res_id"]].append(a)
    rel = pairs("sign_request_completed_document_rel", "sign_request_id")
    of = {a: i for i in ids for a in rel.get(i, [])}
    late = attachments("id = ANY(%s)", (list(of),))
    late.sort(key=lambda a: ("certificate" in (a["name"] or "").lower(), a["id"]))
    for a in late:
        out[of[a["id"]]].append(a)
    kept.carried("sign_completed_document", wanted)
    return out


def file_signed(request, row, files):
    """Every file of a signed request as an attachment of the new one, and the signed PDF as its
    document and its signed copy, with the hash. pan_sign keeps all of them from changing."""
    if not files:
        seen["no_signed"] += 1
        return
    base = row.get("reference") or "document"
    base = base if base.lower().endswith(".pdf") else f"{base}.pdf"
    # Odoo stores a file twice: in the field of the document and to mail to the signers.
    once = list({f["checksum"] or f["id"]: f for f in files}.values())
    twins = [f["id"] for f in files if f not in once and f["checksum"] == once[0]["checksum"]]
    shown = []
    for n, file in enumerate(once, 1):
        plain = file["name"] in ("file", "completed_document", None)
        name = (base if n == 1 else f"{n} {base}") if plain else None
        shown.append(place(file["id"], "sign.oca.request", request.id, None, name))
    for field in ("data", "pan_signed_pdf"):
        place(twins.pop() if twins else shown[0], "sign.oca.request", request.id, field, base)
    pdf = env["ir.attachment"].browse(shown[0]).raw
    cr.execute("UPDATE sign_oca_request SET pan_signed_attachment_id = %s, pan_file_hash = %s "
               "WHERE id = %s", (shown[0], sha256(pdf) if pdf else None, request.id))


class Requests:
    def __init__(self, templates, roles, tags):
        self.templates, self.roles, self.tags = templates, roles, tags
        self.unknown = {}

    def contact(self, item, partners):
        """Who signed. A contact that is gone is made again, archived, with the address."""
        if item.get("partner_id") in partners:
            return item["partner_id"]
        email = item.get("signer_email") or "Signer who is no longer a contact"
        if email not in self.unknown:
            self.unknown[email] = env["res.partner"].create({
                "name": email, "email": item.get("signer_email"), "active": False}).id
            seen["contact"] += 1
        return self.unknown[email]

    def signer(self, item, log, partners):
        day = item.get("signing_date")
        at = log.get(item["id"]) or (datetime.combine(day, time()) if day else None)
        how = [f"Code by SMS to {item['sms_number']}"] if item.get("sms_number") else []
        if item.get("itsme_validation_hash") or item.get("itsme_signer_name"):
            who = (item.get("itsme_signer_name"), item.get("itsme_signer_birthdate"))
            how.append("itsme: " + ", ".join(str(w) for w in who if w))
        role = self.roles.get(item.get("role_id")) or env.ref("sign_oca.sign_role_customer").id
        done = item.get("state") == "completed"
        return {"partner_id": self.contact(item, partners), "role_id": role,
                "signed_on": at if done else False, "pan_email": item.get("signer_email"),
                "pan_identified_by": "; ".join(how) if done and how else False,
                "latitude": item.get("latitude") or 0, "longitude": item.get("longitude") or 0}

    def load(self):
        rows = kept.todo("sign_request")
        items = grouped(kept.rows("sign_request_item"), "sign_request_id")
        shared = [r for r in rows if r.get("state") == "shared" or not items.get(r["id"])]
        seen["shared"] = len(shared)
        skip = {r["id"] for r in shared}
        rows = [r for r in rows if r["id"] not in skip]
        logs = grouped(kept.rows("sign_log"), "sign_request_id")
        tagged = pairs("sign_request_sign_template_tag_rel", "sign_request_id")
        extra = pairs("ir_attachment_sign_request_rel", "sign_request_id")
        for i in range(0, len(rows), BATCH):
            self.batch(rows[i:i + BATCH], items, logs, tagged, extra)

    def batch(self, rows, items, logs, tagged, extra):
        partners = kept.alive("res.partner", {s.get("partner_id") for r in rows
                                              for s in items[r["id"]]})
        about = [str(r.get("reference_doc") or "").partition(",") for r in rows]
        about = [(model, int(i)) if i.isdigit() else ("", 0) for model, _comma, i in about]
        there = kept.now(about)
        companies = kept.alive("res.company", {r.get("communication_company_id") for r in rows})
        vals_list = []
        for row, record in zip(rows, about, strict=True):
            user = users.responsible(row.get("create_uid"))
            company = row.get("communication_company_id")
            state = STATE.get(row.get("state"), "3_cancel")
            signed = {e["sign_request_item_id"]: e["log_date"] for e in logs.get(row["id"], [])
                      if e.get("action") == "sign"}
            signers = [self.signer(s, signed, partners) for s in items[row["id"]]]
            if state == "1_draft":  # the old signatures are not in the original PDF
                seen["waiting"] += 1
                seen["partly"] += any(s["signed_on"] for s in signers)
                for signer in signers:
                    signer.update(signed_on=False, latitude=0, longitude=0)
            until, name = row.get("validity"), row.get("reference") or "Document"
            days = row.get("reminder") if row.get("reminder_enabled", True) else 0
            vals_list.append({
                "name": name, "active": row.get("active") is not False, "state": state,
                "filename": name if name.lower().endswith(".pdf") else f"{name}.pdf",
                "user_id": user, "pan_managed": True, "pan_imported": True,
                "company_id": company if company in companies else users.company[user],
                "template_id": self.templates.made.get(row.get("template_id"), False),
                "record_ref": "{},{}".format(*there[record]) if record in there else False,
                "signatory_data": {}, "pan_message": row.get("message") or False,
                "pan_reminder_days": days or 0,
                "pan_completed_on": max(signed.values(), default=row.get("completion_date"))
                                    if state == "2_signed" else False,
                "pan_valid_until": until if until and until >= Date.today() else False,
                "pan_tag_ids": [Command.set([self.tags[t] for t in tagged.get(row["id"], [])
                                             if t in self.tags])],
                "signer_ids": [Command.create(s) for s in signers],
            })
        made = env["sign.oca.request"].create(vals_list)
        kept.stamp(made, rows)
        ids = {r["id"]: q.id for r, q in zip(rows, made, strict=True)}
        files = signed_files([r for r in rows if r.get("state") == "signed"])
        signer_of = {}
        for row, request in zip(rows, made, strict=True):
            signers = request.signer_ids.sorted("id").ids
            signer_of.update(zip([s["id"] for s in items[row["id"]]], signers, strict=True))
            if row.get("state") == "signed":
                file_signed(request, row, files[row["id"]])
            else:
                template = request.template_id
                pdf = self.templates.pdf.get(template.id)
                if pdf:
                    place(pdf, "sign.oca.request", request.id, "data")
                    if request.state == "1_draft":
                        request.signatory_data = template._get_signatory_data()
            for attachment in extra.get(row["id"], []):
                place(attachment, "sign.oca.request", request.id)
        env.flush_all()
        self.follow(made)
        self.logs(rows, ids, signer_of, logs)
        kept.chatter("sign.request", "sign.oca.request", ids)
        kept.carried("sign_request", ids)
        kept.carried("sign_request_item", signer_of)

    def follow(self, requests):
        """sign_oca shows a request to its followers: whoever sent it has to be one."""
        cr.execute(
            "INSERT INTO mail_followers (res_model, res_id, partner_id) "
            "SELECT 'sign.oca.request', r.id, u.partner_id FROM sign_oca_request r "
            "JOIN res_users u ON u.id = r.user_id WHERE r.id = ANY(%s) AND u.id <> 1 "
            "ON CONFLICT DO NOTHING", (requests.ids,))

    def logs(self, rows, ids, signer_of, logs):
        """The old log, and not the "created" that sign_oca writes for today."""
        cr.execute("DELETE FROM sign_oca_request_log WHERE request_id = ANY(%s)",
                   (list(ids.values()),))
        events = [e for r in rows for e in logs.get(r["id"], [])]
        partners = kept.alive("res.partner", {e.get("partner_id") for e in events})
        cr.execute("SELECT id, partner_id FROM sign_oca_request_signer WHERE request_id = ANY(%s)",
                   (list(ids.values()),))
        person = dict(cr.fetchall())
        values = []
        for e in events:
            uid = e.get("user_id") if e.get("user_id") in users.partner else 1
            signer = signer_of.get(e.get("sign_request_item_id"))
            partner = e.get("partner_id") if e.get("partner_id") in partners else None
            values.append((
                ids[e["sign_request_id"]], signer, uid,
                partner or person.get(signer) or users.partner[uid], e["log_date"],
                ACTION.get(e["action"], "pan_changed"), e.get("ip"), e.get("latitude"),
                e.get("longitude"), e.get("log_hash")))
        if values:
            cr.execute_values(
                "INSERT INTO sign_oca_request_log (request_id, signer_id, uid, partner_id, date, "
                "action, ip, pan_latitude, pan_longitude, pan_hash) VALUES %s", values)
        kept.carried("sign_log", [e["id"] for e in events])


def load_rights():
    for row in kept.rows("res_groups_users_rel", order="uid"):
        if row["group_name"] in RIGHTS and row["uid"] in users.active - {1}:
            env.ref(RIGHTS[row["group_name"]]).write({"user_ids": [Command.link(row["uid"])]})


def main():
    load_rights()
    if not (kept.todo("sign_template") or kept.todo("sign_request")):
        return
    tags, roles = load_tags(), load_roles()
    templates = Templates(roles, tags)
    templates.load()
    Requests(templates, roles, tags).load()
    for key, text in NOTES.items():
        if seen[key]:
            kept.note("Sign: " + text.format(seen[key]))


NOTES = {
    "waiting": "{} requests waited for a signature. They are drafts with the original PDF. Nobody "
               "was mailed and the old links no longer work: press Send to ask again.",
    "partly": "{} of those were signed by some. Everyone signs again; the log says who had signed.",
    "no_signed": "{} signed requests have no signed PDF in this backup. All else of them is here.",
    "shared": "{} requests by public link, without a signer, are not carried over.",
    "contact": "{} signers were no contact any more. They are archived ones with their address.",
    "merged": "{} templates had more than one PDF. They are one now, in the same order.",
    "no_pdf": "{} templates without a PDF are not carried over.",
    "choice": "{} fields on templates were a choice without choices. They are text fields now.",
}

main()
