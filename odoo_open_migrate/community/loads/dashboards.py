"""Enterprise's edited dashboards and spreadsheets into Open Dashboards (`pan_dashboards`, on OCA's
`spreadsheet_oca` and `spreadsheet_dashboard_oca`).

Dashboards are Community's own table and are there already, but without what was changed in them:
Enterprise keeps the last saved state (the snapshot) and the changes after it (the revisions)
apart. Both are made by o-spreadsheet, the open engine Community and OCA use too, so that engine
puts them together here (`REPLAY`, in the node of Odoo's image) and what is written is the finished
spreadsheet. Where it goes:

    a dashboard someone made      the finished one becomes the dashboard, in place
    a dashboard of an Enterprise  the same: strip_records.py left it, and no module is left whose
    module, changed               upgrade would write over it
    a dashboard of Odoo that      a new dashboard "<name> (edited)" next to it: an upgrade of the
    someone changed               module would put Odoo's version back over the changes
    documents_document,           spreadsheet.spreadsheet, the app Spreadsheets: name, owner, who
    handler spreadsheet           may read or edit it, company, archived, chatter, its folder as tag
    spreadsheet_template          spreadsheet.spreadsheet with the tag "Template"
    spreadsheet_revision          part of the finished spreadsheet

Until 17.0 the folder says who may open a spreadsheet: its read groups become readers, its write
groups contributors, and for a group that is gone the people who had it. Someone reads or changes
only their own where the folder said so. A spreadsheet without a company is of the company of its
folder.

Changes that this version of the engine cannot make end where the first of them is; the report
counts those spreadsheets. Not carried: comments in cells, versions with a name, thumbnails, links
to a shared copy. A sheet that reads an app that is not here opens with errors in those cells; the
report counts them.
"""

import json
import subprocess
import tempfile
from base64 import b64encode
from collections import defaultdict
from contextlib import suppress
from pathlib import Path

from odoo import Command
from odoo.tools import file_open
from odoo.tools.js_transpiler import is_odoo_module, transpile_javascript

quiet = "tracking_disable mail_create_nosubscribe mail_create_nolog mail_notrack"
quiet += " mail_auto_subscribe_no_notify"
env = env(context={**env.context, "active_test": False, **dict.fromkeys(quiet.split(), True)})
cr = env.cr
NODE, SECONDS = ("node", "--max-old-space-size=1024"), 120  # per spreadsheet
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
        if rows and "revision_uuid" not in rows[0]:
            old = len({(r.get("res_model"), r.get("res_id")) for r in rows})
            kept.note(f"Spreadsheets whose last changes are kept as an older Odoo did: {old}. They "
                      "are as they were last saved.")  # fmt: skip
            rows = []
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
        self.in_saved(chain, data.get("revisionId"))
        return out

    def in_saved(self, chain, saved):
        """The changes before the saved state are in it."""
        at, ids = START, []
        while at != saved and at in chain:
            row = chain.pop(at)
            ids.append(row["id"])
            at = row["revision_uuid"]
        if at == saved:
            kept.carried("spreadsheet_revision", ids)


# argv: the engine's files, one saved state with its changes, the answer. What Odoo's screens ask
# of a browser gets a stand-in that does nothing: they are not needed to change a spreadsheet.
REPLAY = r"""
const fs = require("fs"), vm = require("vm");
const read = (i) => JSON.parse(fs.readFileSync(process.argv[i]));
function nothing() {
    const p = new Proxy(function () {}, {
        get: (t, k) => k === "prototype" ? t.prototype : k === "then" ? undefined
            : k === Symbol.toPrimitive ? () => "" : k === Symbol.iterator ? function* () {} : p,
        construct: () => p, apply: () => p, set: () => true, has: () => true,
    });
    return p;
}
globalThis.crypto ??= require("crypto").webcrypto;
for (const name of ("document window navigator location history localStorage sessionStorage " +
    "HTMLElement Element Node Text Comment CharacterData DocumentFragment ShadowRoot Image " +
    "DOMTokenList DOMParser XMLSerializer XMLHttpRequest MutationObserver ResizeObserver " +
    "customElements CSS Range Event Chart matchMedia getComputedStyle " +
    "requestAnimationFrame").split(" "))
    if (!(name in globalThis)) globalThis[name] = nothing();
const defined = {}, loaded = {};
globalThis.odoo = {
    debug: "", loader: nothing(), define: (name, _deps, make) => { defined[name] = make; },
};
function need(name) {
    if (name in loaded) return loaded[name];
    loaded[name] = {};
    try { loaded[name] = defined[name](need); } catch { loaded[name] = nothing(); }
    return loaded[name];
}
console.debug = console.log = () => {};
for (const [path, code] of read(2)) try { vm.runInThisContext(code, { filename: path }); } catch {}
const { Model, registries } = need("@odoo/o-spreadsheet");
Object.keys(defined).filter((name) => name.startsWith("@spreadsheet")).forEach(need);
if (registries.corePluginRegistry.contains("odooChartCorePlugin") !== true)
    process.exit(3);  // no engine: nothing here can be right
for (const kind of ["coreViewsPluginRegistry", "statefulUIPluginRegistry", "featurePluginRegistry"])
    registries[kind].getKeys().forEach((key) => registries[kind].remove(key));
function finish(data, changes) {
    const copy = JSON.parse(JSON.stringify([data, changes]));
    const model = new Model(copy[0], { mode: "readonly", custom: {} }, copy[1]);
    for (const id of model.getters.getOdooChartIds()) {
        // A chart writes the look of its series only when it has figures: as many as it has looks.
        const chart = model.getters.getChart(id), look = chart._dataSets;
        chart.dataSource = { isReady: () => true, getData: () => ({ datasets: look }) };
    }
    const out = JSON.parse(JSON.stringify(model.exportData()));
    if (changes.length && out.revisionId !== changes[changes.length - 1].nextRevisionId)
        throw new Error("not all changes were made");
    return out;
}
const [data, changes] = read(3);
let best = null, good = 0, bad = changes.length;
try { best = finish(data, changes); good = bad; } catch {}
while (bad - good > 1) {  // the most changes that can be made
    const n = (good + bad) >> 1;
    try { best = finish(data, changes.slice(0, n)); good = n; } catch { bad = n; }
}
fs.writeFileSync(process.argv[4], JSON.stringify([best, good]));
process.exit(0);
"""


def engine():
    """The engine and Odoo's own parts of it, as the browser gets them."""
    out, wanted = {}, ("/spreadsheet/static/src/", "/web/static/src/", "/web/static/lib/luxon/")
    for bundle in ("web.assets_backend", "spreadsheet.o_spreadsheet"):
        for path, full, *_more in env["ir.asset"]._get_asset_paths(bundle, {}):
            if not path.endswith(".js") or not path.startswith(wanted) or path in out:
                continue
            with file_open(full, "r") as file:
                code = file.read()
            out[path] = transpile_javascript(path, code) if is_odoo_module(path, code) else code
    return list(out.items())


def message(before, row):
    """A kept change as the engine reads it."""
    out = json.loads(row["commands"])
    if isinstance(out, list):  # only the commands, without the message around them
        out = {"type": "REMOTE_REVISION", "version": 1, "commands": out}
    return dict(
        out, clientId="before", serverRevisionId=before, nextRevisionId=row["revision_uuid"]
    )


def finished(work):
    """[(saved state, its changes)] to the finished spreadsheets. One whose changes cannot all
    be made is as far as they can; the rest of its changes stays in what did not come along.
    Each has a process, a time and a memory of its own: one that asks for a sheet of billions of
    rows, or breaks the engine, is as it was last saved and the next one does not notice."""
    global partly
    out = [data for data, _changes in work]
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder, name) for name in ("replay.js", "engine", "work", "answer")]
        if any(changes for _data, changes in work):
            paths[0].write_text(REPLAY)
            paths[1].write_text(json.dumps(engine()))
        for i, (data, changes) in enumerate(work):
            if not changes:
                continue
            paths[2].write_text(json.dumps([data, [message(*c) for c in changes]]))
            paths[3].write_text("[null, 0]")
            with suppress(subprocess.TimeoutExpired):
                ran = subprocess.run([*NODE, *paths], timeout=SECONDS, stderr=subprocess.DEVNULL)
                assert ran.returncode != 3, "o-spreadsheet does not start"
            data, made = json.loads(paths[3].read_text())
            out[i] = data or out[i]
            partly += made < len(changes)
            kept.carried("spreadsheet_revision", [row["id"] for _before, row in changes[:made]])
    return out


revisions, missing, partly = Revisions(), 0, 0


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
        # No upgrade writes over what a module that is gone brought: that is theirs now.
        "DELETE FROM ir_model_data WHERE model = %s AND res_id = ANY(%s) "
        "AND module IN (SELECT name FROM oom_enterprise.off)",
        (model, dashboards.ids),
    )
    cr.execute(
        "SELECT res_id FROM ir_model_data WHERE model = %s AND module != '__export__' "
        "AND NOT coalesce(noupdate, false)",
        (model,),
    )
    of_odoo, copies, work = {i for (i,) in cr.fetchall()}, 0, []
    for dashboard in dashboards:
        data = parse(raw(snapshots.get(dashboard.id))) or parse(dashboard.spreadsheet_data)
        if not data:
            continue
        changes = revisions.after(model, dashboard.id, data)
        if not changes and dashboard.id not in snapshots:
            continue
        work.append((dashboard, data, changes))
    for (dashboard, *_saved), data in zip(work, finished([w[1:] for w in work]), strict=True):
        target = dashboard
        if dashboard.id in of_odoo:
            target = dashboard.copy({"name": f"{dashboard.name} (edited)"})
            copies += 1
        target.spreadsheet_binary_data = encoded(data)
        missing += reads_what_is_gone(data)
        if dashboard.id in snapshots:
            env["ir.attachment"].sudo().browse(snapshots[dashboard.id]).unlink()
        kept.carried("spreadsheet_dashboard", dashboard.ids)
    cr.execute(
        "SELECT count(*) FROM spreadsheet_dashboard d WHERE d.active AND d.is_published AND NOT "
        "EXISTS (SELECT 1 FROM res_groups_spreadsheet_dashboard_rel r "
        "WHERE r.spreadsheet_dashboard_id = d.id)"
    )
    if hidden := cr.fetchone()[0]:
        kept.note(f"Dashboards for a user group that is gone: {hidden}. Only who manages "
                  "dashboards sees them: choose who may under Configuration.")  # fmt: skip
    if copies:
        kept.note(f"Dashboards of Odoo that were changed: {copies}. The changed one is next to "
                  "Odoo's own, with (edited) behind its name.")  # fmt: skip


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
        self.shared, self.unsure, self.need = defaultdict(list), 0, set()
        for row in kept.rows("documents_access"):
            if row.get("role") and not row.get("expiration_date"):
                self.shared[row["document_id"]].append(row)
        if any("access_internal" not in r for r in rows):
            self.old_folders()

    def old_folders(self):
        self.folders = {r["id"]: r for r in kept.rows("documents_folder")}
        self.gone, self.documents, self.managers = defaultdict(set), set(), set()
        for row in kept.rows("res_groups_users_rel", order="uid, gid"):
            self.gone[row["gid"]].add(row["uid"])
            if row["group_name"].startswith("documents."):
                self.documents.add(row["uid"])
                if row["group_name"].endswith(("_manager", "_system")):
                    self.managers.add(row["uid"])
        self.write, self.read = (  # columns: documents_folder_id, res_groups_id
            kept.pairs(table, *sorted(kept.columns(table))[:2]) if kept.has(table) else None
            for table in ("documents_folder_res_groups_rel", "documents_folder_read_groups")
        )
        used = {g for m in (self.write, self.read) for ids in (m or {}).values() for g in ids}
        self.here = kept.alive("res.groups", used) - set(self.gone)

    def company(self, row):
        """Before 18.0 the company of the folder, or of one above it, counts for what is in it."""
        folder, seen = row, set()
        while folder and not folder.get("company_id") and "access_internal" not in row:
            above = folder.get("parent_folder_id" if seen else "folder_id")
            if above in seen:
                break
            seen.add(above)
            folder = self.folders.get(above)
        return folder and folder.get("company_id")

    def of_folder(self, row):
        """({readers}, {editors}, [groups that read], [groups that edit])"""
        folder = self.folders.get(row.get("folder_id"))
        write, read = (
            set((m or {}).get(row.get("folder_id"), [])) for m in (self.write, self.read)
        )
        if not folder or None in (self.write, self.read) or (
            (write | read) - self.here - set(self.gone)
        ):  # fmt: skip
            self.unsure += 1
            return set(), set(self.managers), set(), set()
        if not write | read:
            view, edit = set(), set(self.documents)
        else:
            view, edit = ({u for g in groups for u in self.gone.get(g, ())}
                          for groups in (read, write))  # fmt: skip
        read, write = read & self.here, write & self.here
        if folder.get("user_specific"):
            view, read = set(), set()
        if folder.get("user_specific_write"):
            view, read, edit, write = view | edit, read | write, set(), set()
        return view, edit | self.managers, read, write

    def of(self, row):
        view, edit, read, write = set(), set(), set(), set()
        every = row.get("access_internal")
        if "access_internal" not in row:
            view, edit, read, write = self.of_folder(row)
        elif every in ("view", "edit"):
            (read if every == "view" else write).add(EVERYONE.id)
        for access in self.shared[row["id"]]:
            if user := self.of_partner.get(access["partner_id"]):
                (view if access["role"] == "view" else edit).add(user)
        owner = row.get("owner_id") if row.get("owner_id") in self.users else env.uid
        of_groups = env["res.groups"].browse(sorted(read | write)).all_user_ids.ids
        self.need |= {owner, *view, *edit, *of_groups}
        return {
            "owner_id": owner,
            "reader_ids": [Command.set(sorted(view & self.internal))],
            "contributor_ids": [Command.set(sorted(edit & self.internal))],
            "reader_group_ids": [Command.set(sorted(read))],
            "contributor_group_ids": [Command.set(sorted(write))],
        }


def load_spreadsheets(table, model, rows, vals_of):
    """Documents and templates: the same content, another place for the rest."""
    global missing
    snapshots, made, empty = files(model, "spreadsheet_snapshot"), {}, 0
    content = files(model, "spreadsheet_binary_data")
    work = []
    for row in rows:
        main = row.get("attachment_id") or content.get(row["id"])
        main = main if main in kept.alive("ir.attachment", [main]) else None
        data = parse(raw(snapshots.get(row["id"]))) or parse(raw(main))
        if data:
            work.append((row, main, data, revisions.after(model, row["id"], data)))
        else:
            empty += 1
    for (row, main, *_saved), data in zip(work, finished([w[2:] for w in work]), strict=True):
        new = env["spreadsheet.spreadsheet"].create({
            "name": kept.text(row.get("name")) or "Spreadsheet",
            "active": row.get("active") is not False,
            "spreadsheet_binary_data": encoded(data), **vals_of(row),
        })  # fmt: skip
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
            "company_id": access.company(row),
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
    if access.unsure:
        kept.note(f"Spreadsheets whose folder does not say who could open them: {access.unsure}. "
                  "Only their owner and who managed Documents can: share them again.")  # fmt: skip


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
            "company_id": row.get("company_id"),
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
if partly:
    kept.note(f"Spreadsheets whose last changes could not all be made again: {partly}. They have "
              "the changes up to the first that could not, or are as last saved.")  # fmt: skip
