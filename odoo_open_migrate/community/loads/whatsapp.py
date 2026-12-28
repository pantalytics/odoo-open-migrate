"""WhatsApp accounts and templates into Open WhatsApp (`pan_whatsapp`, on the OCA's gateway).

An account comes without its keys, so nothing is sent or received before somebody connects it. A
template comes as a draft: Meta tells its state after Download Templates. Messages that were sent
stay in the conversations and on the documents.
"""

import re
import secrets

env = env(context={**env.context, "active_test": False}, su=True)
cr = env.cr
KIND = {"marketing": ("marketing",), "utility": ("utility",), "authentication": ("authentication",)}
SOURCE = {"user_name": ("user name",), "user_phone": ("user mobile", "user phone"),
          "field": ("field",), "link": ("portal",), "text": ("free",)}  # fmt: skip


def accounts():
    shape = Shape.find(
        "whatsapp", what="WhatsApp accounts", own=(("Phone Number ID",), ("Account ID",))
    )
    if not shape:
        return None, {}
    a = shape.ask(
        name=("char", ("Name",), None), number=("char", ("Phone Number ID",), None),
        account=("char", ("Account ID",), None), app=("char", ("App ID",), None),
    )  # fmt: skip
    people, new = kept.many(shape.model, "res.users"), {}
    allowed = kept.many(shape.model, "res.company")
    for row in kept.todo(shape.table):
        companies = sorted(kept.alive("res.company", allowed.get(row["id"], [])))
        gateway = env["mail.gateway"].create({
            "name": row.get(a["name"]) or "WhatsApp", "gateway_type": "whatsapp",
            # Meta's own key does not come along; this one only fills a field that may not be empty.
            "token": f"to-connect-{secrets.token_hex(8)}", "webhook_key": secrets.token_urlsafe(16),
            "whatsapp_from_phone": row.get(a["number"]),
            "whatsapp_account_id": row.get(a["account"]),
            "pan_app_id": row.get(a["app"]),
            "company_id": companies[0] if len(companies) == 1 else False,
            "member_ids": sorted(kept.alive("res.users", people.get(row["id"], []))),
        })  # fmt: skip
        new[row["id"]] = gateway.id
    kept.moved(shape.model, "mail.gateway", new)
    kept.carried(shape.table, new)
    if new:
        kept.note(f"WhatsApp: {len(new)} accounts have to be connected again at Meta, with a new "
                  "address and new keys.")  # fmt: skip
    return shape.model, new


def variables(model, new, language):
    """How each {{1}} of a template is filled."""
    shape = Shape.find("whatsapp", model, what="WhatsApp variables", own=(("Sample Value",),))
    if not shape:
        kept.note("WhatsApp: how the variables of a template are filled was not recognised.")
        return
    at = shape.column("many2one", relation=model)
    v = shape.ask(
        name=("char", ("Placeholder", "Name"), None),
        place=("selection", ("Variable location",), None),
        source=("selection", ("Type",), None), sample=("char", ("Sample Value",), None),
        path=("char", ("Field",), None),
    )  # fmt: skip
    refused, done = 0, []
    for row in kept.todo(shape.table):
        if row[at] not in new:
            continue
        template = env["mail.whatsapp.template"].browse(new[row[at]])
        number = re.sub(r"\D", "", str(row.get(v["name"]) or ""))
        place = one_of(row.get(v["place"]), {"header": ("header",), "body": ("body",)})
        line = template.variable_ids.filtered(
            lambda x, n=number, p=place: x.line_type == p and re.sub(r"\D", "", x.name) == n
        )[:1]
        source = one_of(row.get(v["source"]), SOURCE)
        if not line or not source:
            refused += 1
            continue
        values = {"pan_source": source, "sample_value": row.get(v["sample"]) or "-"}
        if source == "field":
            values["field_name"] = row.get(v["path"])
        try:
            with cr.savepoint():
                line.write(values)
                env.flush_all()
        except Exception:  # a field that may not go to a customer, or no page to link to
            env.invalidate_all()
            refused += 1
            continue
        done.append(row["id"])
    kept.carried(shape.table, done)
    if refused:
        kept.note(f"WhatsApp: {refused} variables of templates have to be filled in again.")


def templates(account_model, gateways):
    shape = Shape.find("whatsapp", account_model, "ir.model", what="WhatsApp templates",
                       own=(("Body", "Template Body"),))  # fmt: skip
    if not shape:
        kept.note(
            "WhatsApp: the templates were not recognised. Download Templates gets them from Meta."
        )
        return
    t = shape.ask(
        name=("char", ("Name",), None), body=(("text", "html"), ("Body", "Template Body"), None),
        account=("many2one", (), account_model), model=("many2one", (), "ir.model"),
        language=("selection", ("Language",), None), category=("selection", ("Category",), None),
        meta=("char", ("Template Name",), None),
    )  # fmt: skip
    footer = shape.column("char", "Footer Message", "Footer")
    header = shape.column("char", "Template Header Text", "Header Text", "Header")
    kind = shape.column("selection", "Header Type")
    shape.rest()
    Template, new, left, media = env["mail.whatsapp.template"], {}, 0, 0
    languages = {code for code, _name in Template._fields["language"]._description_selection(env)}
    models = kept.alive("ir.model", {r.get(t["model"]) for r in kept.rows(shape.table)})
    for row in kept.todo(shape.table):
        gateway, language = gateways.get(row.get(t["account"])), row.get(t["language"])
        category = one_of(row.get(t["category"]), KIND)
        if not (gateway and category and row.get(t["body"]) and language in languages
                and row.get(t["model"]) in models):  # fmt: skip
            left += 1
            continue
        values = {
            "name": kept.text(row.get(t["name"])) or "-", "body": row[t["body"]],
            "language": language, "category": category, "gateway_id": gateway, "state": "draft",
            "model_id": row[t["model"]], "footer": row.get(footer) if footer else False,
        }  # fmt: skip
        if t["meta"] and row.get(t["meta"]):
            values["template_name"] = row[t["meta"]]
        said = str(row.get(kind) or "none") if kind else "none"
        if said == "text" and header:
            values.update(pan_header_type="text", header=row.get(header))
        elif said not in ("none", "text"):
            media += 1
        try:
            with cr.savepoint():
                new[row["id"]] = Template.create(values).id
                env.flush_all()
        except Exception:  # two with one name on an account, or a text Meta would refuse
            env.invalidate_all()
            new.pop(row["id"], None)
            left += 1
    kept.moved(shape.model, "mail.whatsapp.template", new)
    kept.carried(shape.table, new)
    variables(shape.model, new, t["language"])
    if new:
        kept.note(f"WhatsApp: {len(new)} templates are drafts. Press Download Templates "
                  "after connecting. Add their buttons again.")  # fmt: skip
    if media:
        kept.note(f"WhatsApp: {media} templates had a file above the text. Add it again.")
    if left:
        kept.note(f"WhatsApp: {left} templates could not come along. Download Templates gets them.")


model, gateway_of = accounts()
if model:
    templates(model, {**gateway_of})
else:
    kept.note("WhatsApp: the accounts were not recognised. Connect them again.")
