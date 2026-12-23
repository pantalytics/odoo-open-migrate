"""Enterprise's edited dashboards and spreadsheets into Open Dashboards (`pan_dashboards`, on OCA's
`spreadsheet_oca` and `spreadsheet_dashboard_oca`).

Dashboards are Community's own table and are there already, but without what was changed in them:
Enterprise keeps the last saved state (the snapshot) and the changes after it (the revisions)
apart. Both are made by o-spreadsheet, the open engine Community and OCA use too. Where it goes:

    a dashboard someone made      its snapshot becomes the dashboard, in place
    a dashboard of Odoo that      a new dashboard "<name> (edited)" next to it: an upgrade of the
    someone changed               module would put Odoo's version back over the changes
    documents_document,           spreadsheet.spreadsheet, the app Spreadsheets: name, owner, who
    handler spreadsheet           may read or edit it, company, archived, chatter, its folder as tag
    spreadsheet_template          spreadsheet.spreadsheet with the tag "Template"
    spreadsheet_revision          spreadsheet.oca.revision, only those after the snapshot

Not carried: comments in cells, versions with a name, thumbnails, links to a shared copy. A
sheet that reads an app that is not here opens with errors in those cells; the report counts them.
"""

import json
from base64 import b64encode
from collections import defaultdict

from odoo import Command

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
START = "START_REVISION"  # what o-spreadsheet calls the state before the first change
EVERYONE = env.ref("base.group_user")


def todo(table):
    cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = %s", (table,))
    done = {i for (i,) in cr.fetchall()}
    return [r for r in kept.rows(table) if r["id"] not in done]


def parse(raw):
    """The JSON of a spreadsheet, None when it is empty or something else."""
    try:
        data = json.loads(raw or b"")
    except ValueError:
        return None
    return data if isinstance(data, dict) and data else None


def files(model, field):
    """{record: attachment} of a binary field, parked or not."""
    cr.execute(
        "SELECT res_id, max(id) FROM ir_attachment WHERE res_model IN %s AND res_field = %s "
        "GROUP BY res_id",
        ((model, f"oom:{model}"), field),
    )
    return dict(cr.fetchall())


def raw(attachment):
    return env["ir.attachment"].sudo().browse(attachment).raw if attachment else None


class Revisions:
    """The changes per spreadsheet as a chain: each names the one before it."""

    def __init__(self):
        self.next, self.lost = defaultdict(dict), 0
        rows = kept.rows("spreadsheet_revision")
        uuid = {r["id"]: r["revision_uuid"] for r in rows}
        for row in rows:
            before = uuid.get(row.get("parent_revision_id"), START)
            self.next[row["res_model"], row["res_id"]][before] = row

    def after(self, model, record, data):
        """The changes the saved state does not have yet, in order."""
        chain, out, at = self.next.get((model, record), {}), [], data.get("revisionId") or START
        if chain and at not in chain and at not in {r["revision_uuid"] for r in chain.values()}:
            self.lost += 1  # a saved state of another history: it is used as it is
            return []
        while at in chain:
            row = chain.pop(at)
            out.append((at, row))
            at = row["revision_uuid"]
        return out

    def write(self, changes, model, record):
        vals, done = [], []
        for before, row in changes:
            message = json.loads(row["commands"])
            if isinstance(message, list):  # only the commands, without the message around them
                message = {"type": "REMOTE_REVISION", "version": 1, "commands": message}
            for name in ("clientId", "serverRevisionId", "nextRevisionId"):
                message.pop(name, None)
            vals.append({
                "model": model, "res_id": record, "type": message.get("type"),
                "client_id": "before", "server_revision_id": before,
                "next_revision_id": row["revision_uuid"], "commands": json.dumps(message),
            })  # fmt: skip
            done.append(row["id"])
        env["spreadsheet.oca.revision"].sudo().create(vals)
        kept.carried("spreadsheet_revision", done)


revisions, missing = Revisions(), 0


def reads_what_is_gone(data):
    """Whether a list, pivot or chart is about a model that is not here."""
    models = {part.get("model") for kind in ("lists", "pivots")
              for part in (data.get(kind) or {}).values()}  # fmt: skip
    for sheet in data.get("sheets") or []:
        for figure in sheet.get("figures") or []:
            models.add(((figure.get("data") or {}).get("metaData") or {}).get("resModel"))
    return any(m not in env for m in models if m)


def encoded(data):
    return b64encode(json.dumps(data).encode())


# Dashboards -----------------------------------------------------------------------------------


def load_dashboards():
    global missing
    model = "spreadsheet.dashboard"
    cr.execute("SELECT id FROM oom_enterprise.carried WHERE name = 'spreadsheet_dashboard'")
    done = {i for (i,) in cr.fetchall()}
    snapshots = files(model, "spreadsheet_snapshot")
    changed = set(snapshots) | {i for m, i in revisions.next if m == model}
    dashboards = env[model].browse(sorted(kept.alive(model, changed - done)))
    cr.execute(
        "SELECT res_id FROM ir_model_data WHERE model = %s AND module != '__export__' "
        "AND NOT coalesce(noupdate, false)",
        (model,),
    )
    of_odoo, later, copies = {i for (i,) in cr.fetchall()}, 0, 0
    for dashboard in dashboards:
        data = parse(raw(snapshots.get(dashboard.id))) or parse(dashboard.spreadsheet_data)
        if not data:
            continue
        changes = revisions.after(model, dashboard.id, data)
        if not changes and dashboard.id not in snapshots:
            continue
        target = dashboard
        if dashboard.id in of_odoo:
            target = dashboard.copy({"name": f"{dashboard.name} (edited)"})
            copies += 1
        target.spreadsheet_binary_data = encoded(data)
        revisions.write(changes, model, target.id)
        later += bool(changes)
        missing += reads_what_is_gone(data)
        if dashboard.id in snapshots:
            env["ir.attachment"].sudo().browse(snapshots[dashboard.id]).unlink()
        kept.carried("spreadsheet_dashboard", dashboard.ids)
    if copies:
        kept.note(f"Dashboards of Odoo that were changed: {copies}. The changed one is next to "
                  "Odoo's own, with (edited) behind its name.")  # fmt: skip
    if later:
        kept.note(f"Dashboards with changes made after they were last saved: {later}. Open "
                  "them once with Edit and close them: then everyone sees them.")  # fmt: skip


# Spreadsheets ---------------------------------------------------------------------------------


def tag(name, made={}):  # noqa: B006
    if name not in made:
        Tag = env["spreadsheet.spreadsheet.tag"]
        made[name] = (Tag.search([("name", "=", name)], limit=1) or Tag.create({"name": name})).id
    return made[name]


class Access:
    """Since 18.0 a document says itself who may open it; before, its folder did."""

    def __init__(self, rows):
        users = env["res.users"].search([])
        self.users = set(users.ids)
        self.internal = set(users.filtered(lambda u: not u.share and u.active).ids)
        self.of_partner = {u.partner_id.id: u.id for u in users if u.id in self.internal}
        self.shared = defaultdict(list)
        for row in kept.rows("documents_access"):
            if row.get("role") and not row.get("expiration_date"):
                self.shared[row["document_id"]].append(row)
        self.old = any("access_internal" not in r for r in rows)
        self.need = set()

    def of(self, row):
        may = {"view": set(), "edit": set()}
        for access in self.shared[row["id"]]:
            user = self.of_partner.get(access["partner_id"])
            if user:
                may[access["role"]].add(user)
        owner = row.get("owner_id") if row.get("owner_id") in self.users else env.uid
        self.need |= {owner} | may["view"] | may["edit"]
        every = row.get("access_internal")
        if every in may:
            self.need |= self.internal
        return {
            "owner_id": owner,
            "reader_ids": [Command.set(sorted(may["view"]))],
            "contributor_ids": [Command.set(sorted(may["edit"]))],
            "reader_group_ids": [Command.set(EVERYONE.ids if every == "view" else [])],
            "contributor_group_ids": [Command.set(EVERYONE.ids if every == "edit" else [])],
        }


def load_spreadsheets(table, model, rows, vals_of):
    """Documents and templates: the same content, another place for the rest."""
    global missing
    snapshots, made, empty = files(model, "spreadsheet_snapshot"), {}, 0
    content = files(model, "spreadsheet_binary_data")
    companies = kept.alive("res.company", {r.get("company_id") for r in rows})
    for row in rows:
        main = row.get("attachment_id") or content.get(row["id"])
        main = main if main in kept.alive("ir.attachment", [main]) else None
        data = parse(raw(snapshots.get(row["id"]))) or parse(raw(main))
        if not data:
            empty += 1
            continue
        changes = revisions.after(model, row["id"], data)
        company = row.get("company_id")
        new = env["spreadsheet.spreadsheet"].create({
            "name": kept.text(row.get("name")) or "Spreadsheet",
            "active": row.get("active") is not False,
            "company_id": company if company in companies else False,
            "spreadsheet_binary_data": encoded(data), **vals_of(row),
        })  # fmt: skip
        revisions.write(changes, "spreadsheet.spreadsheet", new.id)
        kept.stamp(new, [row])
        made[row["id"]] = new.id
        missing += reads_what_is_gone(data)
        # the same content is in the new record: do not show it as a file beside it too
        old = env["ir.attachment"].sudo().search([
            ("res_model", "in", (model, f"oom:{model}")), ("res_id", "=", row["id"]),
            "|", ("res_field", "!=", False), ("id", "=", main or 0),
        ])  # fmt: skip
        old.unlink()
    kept.chatter(model, "spreadsheet.spreadsheet", made)
    kept.carried(table, list(made))
    if empty:
        kept.note(f"Spreadsheets without content that can be read: {empty} not carried.")
    return made


def load_documents():
    rows = [r for r in todo("documents_document") if "spreadsheet" in (r.get("handler") or "")
            and not r.get("shortcut_document_id")]  # fmt: skip
    if not rows:
        return
    names = {r["id"]: r.get("name") for r in kept.rows("documents_document")}
    if kept.has("documents_folder"):
        names = {r["id"]: r.get("name") for r in kept.rows("documents_folder")}
    access = Access(rows)

    def vals_of(row):
        folder = kept.text(names.get(row.get("folder_id")))
        return {
            **access.of(row),
            "spreadsheet_tag_ids": [Command.set([tag(folder)] if folder else [])],
        }

    made = load_spreadsheets("documents_document", "documents.document", rows, vals_of)
    if not made:
        return
    env.ref("spreadsheet_oca.group_user").user_ids = [
        Command.link(u) for u in sorted(access.need & access.internal)
    ]
    kept.note(f"Spreadsheets of Documents: {len(made)} are in the app Spreadsheets, with their "
              "folder as tag.")  # fmt: skip
    if access.old:
        kept.note("Before 18.0 the folder said who could open a spreadsheet. Now only its owner "
                  "can: share it again under Contributors or Readers.")  # fmt: skip


def load_templates():
    cr.execute(
        "SELECT res_id FROM ir_model_data WHERE model = 'spreadsheet.template' "
        "AND module IN (SELECT name FROM oom_enterprise.off)"
    )
    shipped = {i for (i,) in cr.fetchall()}
    rows = [r for r in todo("spreadsheet_template") if r["id"] not in shipped]

    def vals_of(row):
        return {
            "owner_id": env.uid,
            "reader_group_ids": [Command.set(EVERYONE.ids)],
            "spreadsheet_tag_ids": [Command.set([tag("Template")])],
        }

    load_spreadsheets("spreadsheet_template", "spreadsheet.template", rows, vals_of)


load_dashboards()
load_documents()
load_templates()
if missing:
    kept.note(f"Dashboards and spreadsheets that read an app that is not here: {missing}. Those "
              "cells show an error.")  # fmt: skip
if revisions.lost:
    kept.note(f"Spreadsheets whose last changes do not fit the saved state: {revisions.lost}. "
              "They are as they were last saved.")  # fmt: skip
