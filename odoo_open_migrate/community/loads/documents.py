"""Documents (Enterprise) to OCA dms with our pan_documents on it.

Where it goes:
- folders (`documents_document` of type folder since 18.0, `documents_folder` before) to
  `dms.directory`: the tree, owner, tags, stars, mail address, dates. Top folders become top
  folders of the storage "Company"; a folder of one company goes to a storage of that company.
  Someone's My Drive becomes a folder "My Drive (name)" only they can open.
- files and links to `dms.file`: name, folder, owner, contact, linked record, tags, lock,
  archived, dates, chatter. The content is not copied: an attachment that belonged to the
  document itself becomes the file's content, one that belongs to a record (a bill's PDF)
  stays on the record and the file points at it.
- tags to `dms.tag`, in a category (the facet before 18.0, "Tags" since).
- access to `dms.access.group`. dms decides per folder; where a file was open to fewer people
  than its folder it gets "Only for" (`pan_access_group_ids`). Nobody sees more than before:
  what cannot be told, or cannot be said in dms, is left closed, with a note.

Not carried (each with a note when there are any): share links, shortcuts, requests for a file
that never came, spreadsheets, access that ends on a date, stars on files. A folder in the trash
is not made again; its files go to the first folder above it that is still there, archived.
"""
# fmt: off

from collections import Counter, namedtuple
from itertools import groupby

from odoo.fields import Datetime

BATCH = 1000
PARKED = ("documents.document", "oom:documents.document")
LEVEL = {None: 0, "none": 0, "view": 1, "edit": 2}
# internal: what every colleague may do; view, edit: user ids; r*: res.groups ids (before 18.0)
Spec = namedtuple("Spec", "internal view edit owner rview redit")
NOBODY = Spec("none", frozenset(), frozenset(), None, frozenset(), frozenset())

env = env(
    context=dict(
        env.context, lang="en_US", active_test=False, tracking_disable=True, mail_notrack=True,
        mail_create_nolog=True, mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True,
        pan_documents_no_folder=True, dms_file=True,
    )
)
cr = env.cr
seen = Counter()  # what the notes count


def clean(name, default):
    """A name dms accepts: one path part, not too long."""
    name = (name or "").replace("\0", "").replace("/", "-").strip()
    while len(name.encode()) > 200:
        name = name[:-10]
    return default if name in ("", ".", "..") else name


class Names:
    """Unique names per folder, the way dms numbers them: "a(1).txt"."""

    def __init__(self):
        self.taken, self.last = {}, {}

    def add(self, where, name, split=False):
        taken = self.taken.setdefault(where, set())
        stem, dot, ext = name.rpartition(".") if split and "." in name[1:] else (name, "", "")
        new, n = name, self.last.get((where, name), 0)
        while new in taken:
            n += 1
            new = f"{stem}({n}){dot}{ext}"
        self.last[where, name] = n
        taken.add(new)
        return new


class People:
    """Users, and the dms access groups that stand for what they may do."""

    def __init__(self):
        users = env["res.users"].search([])
        self.all, self.share = set(users.ids), set(users.filtered("share").ids)
        self.active = set(users.filtered("active").ids) - self.share
        self.of_partner, self.cache = {}, {}
        for user in users:
            self.of_partner.setdefault(user.partner_id.id, set()).add(user.id)

    def owner(self, uid):
        """OdooBot owns what belongs to the company, so it is no owner."""
        return uid if uid in self.all and uid != 1 and uid not in self.share else None

    def names(self, uids):
        users = env["res.users"].browse(sorted(uids)).mapped("name")
        return ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")

    def group(self, name, uids=(), groups=(), write=False, unlink=False):
        key = (frozenset(uids), frozenset(groups), write, unlink)
        if key not in self.cache:
            Group, new, n = env["dms.access.group"], name, 1
            while Group.search_count([("name", "=", new)], limit=1):
                n += 1
                new = f"{name} ({n})"
            self.cache[key] = Group.create({
                "name": new, "perm_create": write, "perm_write": write, "perm_unlink": unlink,
                "group_ids": [(6, 0, list(groups))], "explicit_user_ids": [(6, 0, list(uids))],
            }).id
        return self.cache[key]

    def groups(self, spec):
        """The access groups of a folder or a file. Nobody at all: administrators only."""
        everyone, admins = env.ref("base.group_user").ids, env.ref("base.group_system").ids
        edit, own = spec.edit - {spec.owner}, frozenset([spec.owner]) - {None}
        view = spec.view - edit - own
        titles = {ids: ", ".join(env["res.groups"].browse(sorted(ids)).mapped("name"))[:80]
                  for ids in (spec.rview, spec.redit)}
        out = [self.group(*args) for wanted, *args in (
            (LEVEL[spec.internal] == 1, "Internal users: view", (), everyone),
            (LEVEL[spec.internal] == 2, "Internal users: edit", (), everyone, True),
            (spec.rview, "View: " + titles[spec.rview], (), spec.rview),
            (spec.redit, "Edit: " + titles[spec.redit], (), spec.redit, True),
            (view, "View: " + self.names(view), view),
            (edit, "Edit: " + self.names(edit), edit, (), True),
            (own, "Owner: " + self.names(own), own, (), True, True),
        ) if wanted]
        seen["closed"] += not out
        return out or [self.group("Administrators only", (), admins, True, True)]

    def reads(self, spec, uid):
        return (uid == spec.owner or uid in spec.view or uid in spec.edit
                or (LEVEL[spec.internal] > 0 and uid not in self.share))

    def covers(self, file, folder):
        """Whether everyone who can open (or change) the folder may do so with the file."""
        readers = folder.view | folder.edit | ({folder.owner} - {None})
        if (LEVEL[file.internal] < LEVEL[folder.internal]
                or not all(self.reads(file, uid) for uid in readers)):
            return False
        inside = self.all - self.share if file.internal == "edit" else set()
        return folder.edit <= file.edit | {file.owner} | inside


people = People()
names = Names()


def access_rows():
    """{document id: ({users who view}, {users who edit})} from the people it was shared with."""
    out, now = {}, Datetime.now()
    for row in kept.rows("documents_access"):
        if not row.get("role"):
            continue  # only says when someone last opened it
        if row.get("expiration_date"):
            seen["expiring"] += row["expiration_date"] > now
            continue
        users = people.of_partner.get(row["partner_id"], set())
        seen["no_login"] += not users
        view, edit = out.setdefault(row["document_id"], (set(), set()))
        (edit if row["role"] == "edit" else view).update(users)
    return out


def spec_of(row, shared):
    view, edit = shared.get(row["id"], (set(), set()))
    return Spec(row.get("access_internal") or "none", frozenset(view), frozenset(edit),
                people.owner(row.get("owner_id")), frozenset(), frozenset())


def old_folders():
    """`documents_folder`, the table of 17.0 and before, in the shape of the new one."""
    def by_group(table):
        if not kept.has(table):
            return None
        columns = sorted(kept.columns(table))  # documents_folder_id, res_groups_id
        return kept.pairs(table, *columns[:2])

    write = by_group("documents_folder_res_groups_rel")
    read = by_group("documents_folder_read_groups")
    used = {g for m in (write, read) for ids in (m or {}).values() for g in ids}
    alive = kept.alive("res.groups", used)
    users, managers = env.ref("dms.group_dms_user").id, env.ref("dms.group_dms_manager").id
    out = []
    for row in kept.rows("documents_folder"):
        w, r = (set((m or {}).get(row["id"], [])) for m in (write, read))
        unsure = write is None or read is None or (w | r) - alive
        seen["old_access"] += bool(unsure)
        redit = w & alive | {managers} if unsure or w or r else {users}
        spec = NOBODY._replace(redit=frozenset(redit), rview=frozenset(r & alive))
        out.append(dict(row, folder_id=row.get("parent_folder_id"), spec=spec, active=True,
                        own_only=bool(row.get("user_specific"))))
    return out


def load_tags():
    """Tags to `dms.tag`; gives a function: old document id to its new tags."""
    Tag, Category, out = env["dms.tag"], env["dms.category"], {}
    facets = {r["id"]: kept.text(r["name"]) for r in kept.rows("documents_facet")}
    categories = {c.name: c.id for c in Category.search([])}
    tags = {(t.name, t.category_id.id): t.id for t in Tag.search([])}
    for row in kept.rows("documents_tag"):
        category = facets.get(row.get("facet_id")) or "Tags"
        if category not in categories:
            categories[category] = Category.create({"name": category}).id
        key = (kept.text(row["name"]) or "Tag", categories[category])
        if key not in tags:
            color = row.get("color") or 0
            tag = Tag.create({"name": key[0], "category_id": key[1], "color": color})
            kept.translate(tag, "name", row["name"])
            tags[key] = tag.id
        out[row["id"]] = tags[key]
    kept.carried("documents_tag", out)
    kept.carried("documents_facet", facets)
    rel = kept.pairs("document_tag_rel", "documents_document_id", "documents_tag_id")
    return lambda document: sorted({out[t] for t in rel.get(document, []) if t in out})


class Tree:
    """The folders made here. A dms folder and what is under it are of one storage, and a
    storage is of one company or of all."""

    def __init__(self, rows):
        self.rows = {r["id"]: r for r in rows}
        self.made, self.company, self.spec = {}, {}, {}  # by old folder id
        self.storages, self.extra = {}, {}
        # With one company there is nothing to keep apart.
        companies = env["res.company"].search([]).ids
        self.companies = set(companies) if len(companies) > 1 else set()
        env["pan.documents.setup"]._pan_ensure()
        self.root = root = env["dms.directory"].search([("pan_role", "=", "company")], limit=1)
        names.taken["dir", root.id] = set(root.child_directory_ids.mapped("name"))
        names.taken["file", root.id] = set(root.file_ids.mapped("name"))

    def storage(self, company):
        if company not in self.storages:
            Storage, storage = env["dms.storage"], self.root.storage_id
            if company:
                name = f"Company: {env['res.company'].browse(company).name}"
                values = {"name": name, "company_id": company, "save_type": "file"}
                storage = Storage.search([(k, "=", v) for k, v in values.items()], limit=1)
                storage = storage or Storage.create(values)
            self.storages[company] = storage.id
            names.taken["root", storage.id] = set(storage.root_directory_ids.mapped("name"))
        return self.storages[company]

    def alive_above(self, folder_id):
        """The folder itself or the first one above it that was not in the trash."""
        row, passed = self.rows.get(folder_id), set()
        while row and row.get("active") is False and row["id"] not in passed:
            passed.add(row["id"])
            row = self.rows.get(row.get("folder_id"))
        return row

    def top(self, name, spec, company, owner=None):
        """A top folder that no old folder stands for, made once."""
        key = (name, spec, company)
        if key not in self.extra:
            storage = self.storage(company)
            self.extra[key] = env["dms.directory"].create({
                "name": names.add(("root", storage), name), "is_root_directory": True,
                "storage_id": storage, "inherit_group_ids": False, "pan_owner_id": owner,
                "group_ids": [(6, 0, people.groups(spec))]}).id
        return self.extra[key]

    def drive(self, owner, company):
        name = clean(f"My Drive ({people.names([owner])})", "My Drive")
        spec = NOBODY._replace(owner=owner)
        return self.top(name, spec, company, owner), spec

    def load(self):
        todo = [r for r in self.rows.values() if r.get("active") is not False]
        seen["trash"] = len(self.rows) - len(todo)
        while todo:
            ready, wait = [], []
            for row in todo:
                parent = self.alive_above(row.get("folder_id"))
                waits = parent and parent["id"] not in self.made and parent["id"] != row["id"]
                (wait if waits else ready).append((row, parent))
            if not ready:  # a circle in the old data
                ready, wait = [(row, None) for row, _parent in wait], []
            for i in range(0, len(ready), BATCH):
                self.create(ready[i:i + BATCH])
            todo = [row for row, _parent in wait]

    def create(self, pairs):
        vals_list = []
        for row, parent in pairs:
            spec = row["spec"]
            company = row.get("company_id") if row.get("company_id") in self.companies else None
            above = self.made.get(parent["id"]) if parent else None
            if above and self.company[parent["id"]] != company:
                if company:
                    above, seen["company"] = None, seen["company"] + 1
                else:
                    company = self.company[parent["id"]]
            elif not above and spec.owner:
                above, _spec = self.drive(spec.owner, company)
            self.company[row["id"]], self.spec[row["id"]] = company, spec
            storage = self.storage(company)
            where = ("dir", above) if above else ("root", storage)
            vals_list.append({
                "name": names.add(where, clean(kept.text(row.get("name")), "Folder")),
                "inherit_group_ids": False, "group_ids": [(6, 0, people.groups(spec))],
                "pan_owner_id": spec.owner, "tag_ids": [(6, 0, row.get("tags", []))],
                "user_star_ids": [(6, 0, row.get("stars", []))],
                **({"parent_id": above} if above
                   else {"is_root_directory": True, "storage_id": storage})})
        made = env["dms.directory"].create(vals_list)
        kept.stamp(made, [row for row, _parent in pairs])
        self.made.update({row["id"]: d.id for (row, _p), d in zip(pairs, made, strict=True)})

    def place(self, row):
        """(dms folder, who can open it) for a file."""
        company = row.get("company_id") if row.get("company_id") in self.companies else None
        folder = self.alive_above(row.get("folder_id"))
        if folder:
            spec = self.spec[folder["id"]]
            if company in (None, self.company[folder["id"]]):
                return self.made[folder["id"]], spec
            seen["company"] += 1
            name = clean(kept.text(folder.get("name")), "Folder")
            return self.top(name, spec, company), spec
        owner = people.owner(row.get("owner_id"))
        if owner:
            return self.drive(owner, company)
        spec = NOBODY._replace(internal="edit")
        return (self.top("Company", spec, company), spec) if company else (self.root.id, spec)


def load_addresses(tree):
    """Mail to a folder's address keeps landing in that folder."""
    alias_ids = {r["alias_id"]: r["id"] for r in tree.rows.values() if r.get("alias_id")}
    if not alias_ids:
        return
    cr.execute("SELECT id, alias_name, alias_contact, alias_domain_id FROM mail_alias "
               "WHERE id = ANY(%s) AND alias_name IS NOT NULL", (list(alias_ids),))
    rows = cr.fetchall()
    known = dict(env["dms.directory"]._fields["alias_contact"]._description_selection(env))
    for alias, name, contact, domain in rows + [
        (r["id"], r["alias_name"], r.get("alias_contact"), r.get("alias_domain_id"))
        for r in kept.rows("mail_alias") if r["id"] in alias_ids and r.get("alias_name")
    ]:
        directory = env["dms.directory"].browse(tree.made.get(alias_ids[alias]))
        taken = env["mail.alias"].search_count(
            [("alias_name", "=", name), ("alias_domain_id", "=", domain), ("id", "!=", alias)])
        if not directory or taken:
            seen["address"] += 1
            continue
        env["mail.alias"].browse(alias).exists().alias_name = False
        directory.write({"alias_name": name, "alias_process": "files",
                         "alias_contact": contact if contact in known else "followers"})


def attachments_of(rows):
    cr.execute("SELECT id, name, type, url FROM ir_attachment WHERE id = ANY(%s)",
               ([r["attachment_id"] for r in rows if r.get("attachment_id")],))
    return {i: {"id": i, "name": name, "type": kind, "url": url}
            for i, name, kind, url in cr.fetchall()}


def linked_records(rows):
    """{(model, id)} of the records files were about that are still there."""
    wanted = {(r.get("res_model"), r.get("res_id")) for r in rows}
    wanted = sorted((m, i) for m, i in wanted if m and i and m not in PARKED and m in env)
    return {(m, i) for m, group in groupby(wanted, key=lambda pair: pair[0])
            for i in kept.alive(m, [i for _m, i in group])}


def load_files(rows, tree, tagged, shared, old):
    """Create the files of `rows`; {old id: new id}. Contents move by SQL: reading each file
    to write it again would take hours and prove nothing."""
    found, records = attachments_of(rows), linked_records(rows)
    partners = kept.alive("res.partner", {r.get("partner_id") for r in rows})
    keep, vals_list, facts = [], [], []
    for row in rows:
        att = found.get(row.get("attachment_id")) or {}
        url = row.get("url") or att.get("url") if (row.get("type") or "") == "url" else None
        if att.get("type") == "url":
            url, att = url or att["url"], {}
        if url and not url.lower().startswith(("http://", "https://")):
            url = None if ":" in url.split("/")[0] else f"https://{url}"
        if not att and not url:
            seen["empty"] += 1
            continue
        directory, folder_spec = tree.place(row)
        only_for = []
        if not old:
            spec = spec_of(row, shared)
            if not people.covers(spec, folder_spec):
                only_for = people.groups(spec)
                seen["narrow"] += 1
            if not people.covers(folder_spec, spec):
                seen["wider"] += 1
        elif (tree.alive_above(row.get("folder_id")) or {}).get("own_only"):
            owner = people.owner(row.get("owner_id"))
            only_for = people.groups(folder_spec._replace(owner=owner, rview=frozenset()))
        name = clean(kept.text(row.get("name")) or att.get("name") or url, "File")
        record = (row.get("res_model"), row.get("res_id"))
        in_trash = (tree.rows.get(row.get("folder_id")) or {}).get("active") is False
        vals_list.append({
            "name": names.add(("file", directory), name, split=True), "directory_id": directory,
            "active": row.get("active") is not False and not in_trash,
            "attachment_id": False, "pan_url": url, "tag_ids": [(6, 0, tagged(row["id"]))],
            "pan_owner_id": people.owner(row.get("owner_id")),
            "pan_partner_id": row.get("partner_id") if row.get("partner_id") in partners else False,
            "pan_record_ref": f"{record[0]},{record[1]}" if record in records else False,
            "locked_by": row.get("lock_uid") if row.get("lock_uid") in people.all else False,
            "pan_access_group_ids": [(6, 0, only_for)],
        })
        keep.append(row)
        facts.append(att)
    files = env["dms.file"].create(vals_list)
    kept.stamp(files, keep)
    for file, att in zip(files, facts, strict=True):
        if att:
            file._pan_adopt_attachment(att["id"], from_models=PARKED)
    return {row["id"]: f.id for row, f in zip(keep, files, strict=True)}


def previews(ids):
    """The small picture Documents had made of a PDF or an image is dms's preview."""
    fields = env["ir.attachment"]._fields.values()
    columns = ", ".join(f'"{f.name}"' for f in fields if f.store and f.column_type
                        and f.name not in ("id", "res_field"))
    moved = []
    for old, new in ids.items():
        cr.execute("UPDATE ir_attachment SET res_model = 'dms.file', res_field = 'image_1920', "
                   "res_id = %s WHERE res_model IN %s AND res_field = 'thumbnail' AND res_id = %s "
                   "RETURNING id", (new, PARKED, old))
        moved += [i for (i,) in cr.fetchall()]
    if moved:
        cr.execute(f"INSERT INTO ir_attachment (res_field, {columns}) SELECT f.size, {columns} "
                   "FROM ir_attachment, unnest(ARRAY['image_128', 'image_256', 'image_512', "
                   "'image_1024']) AS f(size) WHERE id = ANY(%s)", (moved,))


def main(tagged):
    cr.execute(f"SELECT name, id FROM {kept.SCHEMA}.carried")
    done = set(cr.fetchall())
    old = kept.has("documents_folder")
    rows = [r for r in kept.rows("documents_document")
            if ("documents_document", r["id"]) not in done]
    shared = access_rows()
    stars = kept.pairs("documents_document_res_users_rel", "documents_document_id", "res_users_id")
    folders = [r for r in old_folders() if ("documents_folder", r["id"]) not in done] if old else []
    if not old:
        folders = [dict(r, spec=spec_of(r, shared), tags=tagged(r["id"]),
                        stars=[u for u in stars.get(r["id"], []) if u in people.all])
                   for r in rows if r.get("type") == "folder" and not r.get("shortcut_document_id")]
    folder_ids = set() if old else {r["id"] for r in folders}
    documents = [r for r in rows if r["id"] not in folder_ids]
    files = [r for r in documents if not r.get("shortcut_document_id")
             and "spreadsheet" not in (r.get("handler") or "")]
    seen["star"] = sum(r["id"] in stars for r in files)
    seen["shortcut"] = sum(bool(r.get("shortcut_document_id")) for r in documents)
    seen["spreadsheet"] = len(documents) - len(files) - seen["shortcut"]
    if not (folders or files):
        return
    tree = Tree(folders)
    tree.load()
    load_addresses(tree)
    kept.chatter("documents.folder" if old else "documents.document", "dms.directory", tree.made)
    kept.carried("documents_folder" if old else "documents_document", tree.made)
    made = {}
    for i in range(0, len(files), BATCH):
        ids = load_files(files[i:i + BATCH], tree, tagged, shared, old)
        previews(ids)
        kept.chatter("documents.document", "dms.file", ids)
        kept.carried("documents_document", ids)
        made.update(ids)
    gone = set(made) | set(tree.made)
    kept.carried("documents_access", [r["id"] for r in kept.rows("documents_access")
                                      if r["document_id"] in gone and not r.get("expiration_date")
                                      and people.of_partner.get(r["partner_id"])])
    # Whoever had documents of their own keeps the app; the folders decide what they see.
    users = {r.get(c) for r in rows for c in ("owner_id", "create_uid")}
    users |= {u for view, edit in shared.values() for u in view | edit}
    named = {g for f in folders for g in f["spec"].rview | f["spec"].redit}
    users |= set(env["res.groups"].browse(named - {env.ref("base.group_user").id}).user_ids.ids)
    env.ref("dms.group_dms_user").write(
        {"user_ids": [(4, u) for u in sorted((users & people.active) - {1})]})
    seen["link"] = sum((r.get("access_via_link") or "none") != "none" for r in rows)
    seen["link"] += len(kept.rows("documents_share"))
    for key, text in NOTES.items():
        if seen[key]:
            kept.note("Documents: " + text.format(seen[key]))


NOTES = {
    "link": "{} folders or files were shared by link. Those links stopped working: share again.",
    "wider": "{} files were open to people who cannot open their folder. Those no longer see them.",
    "narrow": "{} files were open to fewer people than their folder. They still are: see Only for.",
    "expiring": "{} times someone had access until a date. Not carried over: it would not end.",
    "no_login": "{} times something was shared with a contact without a login. Not carried over.",
    "closed": "{} folders or files were open to nobody by name. Only administrators open them.",
    "old_access": "the access of {} folders could not be read in full. Fewer people open them now.",
    "company": "{} folders or files of one company were in a folder that is not only that "
               "company's. They are in a top folder of that company's own storage.",
    "trash": "{} folders in the trash are not made again. Their files are archived one level up.",
    "address": "the mail address of {} folders is not carried over: it is in use here.",
    "shortcut": "{} shortcuts are not carried over. What they point to is.",
    "spreadsheet": "{} spreadsheets are not carried over as files.",
    "empty": "{} requests for a file, or files without content, are not carried over.",
    "star": "{} files had a star. Files have no star here, folders do.",
}

main(load_tags())
