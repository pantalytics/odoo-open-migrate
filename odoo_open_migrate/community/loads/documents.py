"""Documents (Enterprise) to OCA dms with our pan_documents on it.

Where it goes:
- folders (`documents_document` of type folder since 18.0, `documents_folder` before) to
  `dms.directory`: the tree, owner, tags, stars, mail address, dates. Top folders become top
  folders of the storage "Company"; a folder of one company goes to a storage of that company.
  Someone's My Drive becomes a folder "My Drive (name)" only they can open.
- files and links to `dms.file`, with their chatter. The content is not copied: the document's
  own attachment becomes the file's content, one of a record (a bill's PDF) stays there and the
  file points at it; tags to `dms.tag`, in a category (the facet before 18.0, "Tags" since);
- access to `dms.access.group`, per folder; a file open to fewer people than its folder gets
  "Only for" (`pan_access_group_ids`). Nobody sees more than before: what cannot be told is
  left closed, with a note. Who had the app has it here; who managed it is a manager here.

Not carried, each with a note: see NOTES. A folder in the trash is not made again; its files
go to the first folder above it that is still there, archived.
"""
# fmt: off

from collections import Counter, namedtuple
from itertools import groupby

from odoo.fields import Datetime

BATCH = 1000
PARKED = ("documents.document", "oom:documents.document")
NEEDS = {
    "pan.documents.setup": "_pan_clean_name _pan_ensure", "dms.access.group": "pan_role",
    "dms.directory": "pan_role pan_owner_id _pan_adopt_address",
    "dms.file": "pan_url pan_owner_id pan_partner_id pan_record_ref pan_access_group_ids "
                "_pan_adopt_attachment _pan_adopt_preview"}
LEVEL = {None: 0, "none": 0, "view": 1, "edit": 2}
# internal: what every colleague may do; view, edit: user ids; r*: res.groups ids (before 18.0)
Spec = namedtuple("Spec", "internal view edit owner rview redit")
NOBODY = Spec("none", frozenset(), frozenset(), None, frozenset(), frozenset())

kept.needs("pan_documents", NEEDS)
env = env(context=dict(
    env.context, lang="en_US", active_test=False, tracking_disable=True, mail_notrack=True,
    mail_create_nolog=True, mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True,
    pan_documents_no_folder=True, dms_file=True))
cr = env.cr
clean = env["pan.documents.setup"]._pan_clean_name  # a name dms accepts
seen = Counter()  # what the notes count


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

    def owner(self, uid):  # OdooBot owns what belongs to the company, so it is no owner
        return uid if uid in self.all and uid != 1 and uid not in self.share else None

    def names(self, uids):
        users = env["res.users"].browse(sorted(uids)).mapped("name")
        return ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")

    def group(self, name, uids=(), groups=(), write=False, unlink=False):
        key = (frozenset(uids), frozenset(groups), write, unlink)
        if key not in self.cache:
            self.cache[key] = env["dms.access.group"].create({
                "name": names.add("group", name), "perm_create": write,
                "perm_write": write, "perm_unlink": unlink, "group_ids": [(6, 0, list(groups))],
                "explicit_user_ids": [(6, 0, list(uids))]}).id
        return self.cache[key]

    def groups(self, spec):
        """The access groups of a folder or a file. Nobody at all: administrators only."""
        everyone, admins = env.ref("base.group_user").ids, env.ref("base.group_system").ids
        # A manager deletes where everyone may edit, and in every folder of 17.0 and before.
        manages = spec.internal == "edit" or rights.manager in spec.redit
        redit = spec.redit - {rights.manager}
        edit, own = spec.edit - {spec.owner}, frozenset([spec.owner]) - {None}
        view = spec.view - edit - own
        titles = {i: ", ".join(env["res.groups"].browse(sorted(i)).mapped("name"))[:80]
                  for i in (spec.rview, redit)}
        out = [self.group(*args) for wanted, *args in (
            (LEVEL[spec.internal] == 1, "Internal users: view", (), everyone),
            (LEVEL[spec.internal] == 2, "Internal users: edit", (), everyone, True),
            (spec.rview, "View: " + titles[spec.rview], (), spec.rview),
            (redit, "Edit: " + titles[redit], (), redit, True),
            (manages, "Documents manager", (), [rights.manager], True, True),
            (view, "View: " + self.names(view), view),
            (edit, "Edit: " + self.names(edit), edit, (), True),
            (own, "Owner: " + self.names(own), own, (), True, True),
        ) if wanted]
        seen["closed"] += not out
        return out or [self.group("Administrators only", (), admins, True, True)]

    def reads(self, spec, uid):
        return (uid == spec.owner or uid in spec.view or uid in spec.edit
                or (LEVEL[spec.internal] > 0 and uid not in self.share))

    def all_read(self, spec, other):
        """Whether everyone who can open `other` can open `spec`."""
        groups = spec.rview | spec.redit
        return ((not LEVEL[other.internal] or LEVEL[spec.internal] > 0)
                and (other.rview | other.redit <= groups or env.ref("base.group_user").id in groups)
                and all(self.reads(spec, uid)
                        for uid in other.view | other.edit | ({other.owner} - {None})))

    def covers(self, file, folder):
        """Whether who opens or changes the folder (its owner does) may do so with the file."""
        if LEVEL[file.internal] < LEVEL[folder.internal] or not self.all_read(file, folder):
            return False
        inside = self.all - self.share if file.internal == "edit" else set()
        return folder.edit | {folder.owner} <= file.edit | {file.owner, None} | inside


class Rights:
    """Who had which of Enterprise's user groups. The groups themselves are gone."""

    def __init__(self):
        self.members, self.now = {}, {}  # {old group: users}, {group of Documents: group here}
        self.user, self.manager = (env.ref(f"dms.group_dms_{g}").id for g in ("user", "manager"))
        for row in kept.rows("res_groups_users_rel", order="uid, gid"):
            self.members.setdefault(row["gid"], set()).add(row["uid"])
            if row["group_name"].startswith("documents."):
                manages = row["group_name"].endswith(("_manager", "_system"))
                self.now[row["gid"]] = self.manager if manages else self.user

    def had(self, group):
        """The people with a group of Documents that is `group` here."""
        return {u for old, new in self.now.items() if new == group for u in self.members[old]}


names, people, rights = Names(), People(), Rights()
for group in env["dms.access.group"].search([]):
    names.add("group", group.name)
    if group.pan_role == "manager":
        people.cache[frozenset(), frozenset([rights.manager]), True, True] = group.id


def access_rows():
    """{document id: ({users who view}, {users who edit})} from the people it was shared with."""
    out = {}
    for row in kept.rows("documents_access"):
        if not row.get("role"):
            continue  # only says when someone last opened it
        if row.get("expiration_date"):
            seen["expiring"] += row["expiration_date"] > Datetime.now()
            continue
        seen["no_login"] += not (users := people.of_partner.get(row["partner_id"], set()))
        out.setdefault(row["document_id"], (set(), set()))[row["role"] == "edit"].update(users)
    return out


def spec_of(row, shared):
    view, edit = map(frozenset, shared.get(row["id"], ((), ())))
    return NOBODY._replace(internal=row.get("access_internal") or "none", view=view, edit=edit,
                           owner=people.owner(row.get("owner_id")))


def old_folders():  # `documents_folder` of 17.0 and before, in the shape of the new one
    write, read = (  # columns: documents_folder_id, res_groups_id
        kept.pairs(table, *sorted(kept.columns(table))[:2]) if kept.has(table) else None
        for table in ("documents_folder_res_groups_rel", "documents_folder_read_groups"))
    used = {g for m in (write, read) for ids in (m or {}).values() for g in ids}
    alive = kept.alive("res.groups", used) - set(rights.members)

    def who(groups):
        """(groups that are here, the people of those that are not)"""
        here = groups & alive | {rights.now[g] for g in groups if g in rights.now}
        gone = [rights.members[g] for g in groups if g in rights.members and g not in rights.now]
        return frozenset(here), frozenset().union(*gone) & people.all

    out = []
    for row in kept.rows("documents_folder"):
        w, r = (set((m or {}).get(row["id"], [])) for m in (write, read))
        unsure = write is None or read is None or (w | r) - alive - set(rights.members)
        seen["old_access"] += bool(unsure)
        (redit, edit), (rview, view) = who(w), who(r)
        redit = redit | {rights.manager} | (set() if unsure or w or r else {rights.user})
        spec = NOBODY._replace(redit=frozenset(redit), rview=rview, edit=edit, view=view)
        out.append(dict(row, folder_id=row.get("parent_folder_id"), spec=spec, active=True))
    return out


def own_only(folder, spec, owner):
    """Who opens a file of `owner` in a folder of 17.0 and before where people read, or
    change, only what is theirs. Nothing when it is no such folder."""
    new, none = (old := spec._replace(owner=owner)), frozenset()
    if folder.get("user_specific"):
        new = new._replace(rview=none, view=none)
    if folder.get("user_specific_write"):
        new = new._replace(rview=new.rview | new.redit, redit=none,
                           view=new.view | new.edit, edit=none)
    return people.groups(new) if new != old else []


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
            tag = Tag.create(dict(name=key[0], category_id=key[1], color=row.get("color") or 0))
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
        companies = env["res.company"].search([]).ids
        self.companies = set(companies if len(companies) > 1 else ())  # else nothing to keep apart
        env["pan.documents.setup"]._pan_ensure()
        self.root = root = env["dms.directory"].search([("pan_role", "=", "company")], limit=1)
        for kind, records in (("dir", root.child_directory_ids), ("file", root.file_ids)):
            names.taken[kind, root.id] = set(records.mapped("name"))
        self.load()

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
        name, spec = f"My Drive ({people.names([owner])})", NOBODY._replace(owner=owner)
        return self.top(clean(name, "My Drive"), spec, company, owner), spec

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
            if parent and above == self.made.get(parent["id"]):
                seen["path"] += not people.all_read(self.spec[parent["id"]], spec)
            storage = self.storage(company)
            where = ("dir", above) if above else ("root", storage)
            vals_list.append({
                "name": names.add(where, clean(kept.text(row.get("name")), "Folder")),
                "inherit_group_ids": False, "group_ids": [(6, 0, people.groups(spec))],
                "pan_owner_id": spec.owner, "tag_ids": [(6, 0, row.get("tags", []))],
                "user_star_ids": [(6, 0, row.get("stars", []))],
                **({"parent_id": above} if above
                   else {"is_root_directory": True, "storage_id": storage})})
        made, rows = env["dms.directory"].create(vals_list), [row for row, _parent in pairs]
        kept.stamp(made, rows)
        self.made.update({row["id"]: d.id for row, d in zip(rows, made, strict=True)})

    def place(self, row):
        """(dms folder, who can open it) for a file."""
        company = row.get("company_id") if row.get("company_id") in self.companies else None
        folder = self.alive_above(row.get("folder_id"))
        if folder:
            spec = self.spec[folder["id"]]
            if company in (None, self.company[folder["id"]]):
                return self.made[folder["id"]], spec
            seen["company"] += 1
            return self.top(clean(kept.text(folder.get("name")), "Folder"), spec, company), spec
        owner = people.owner(row.get("owner_id"))
        if owner:
            return self.drive(owner, company)
        spec = NOBODY._replace(internal="edit")
        return (self.top("Company", spec, company), spec) if company else (self.root.id, spec)


def load_addresses(tree):  # mail to a folder's address keeps landing in that folder
    of = {r["alias_id"]: r["id"] for r in tree.rows.values() if r.get("alias_id")}
    columns = ("id", "alias_name", "alias_contact", "alias_domain_id")
    cr.execute(f"SELECT {', '.join(columns)} FROM mail_alias "
               "WHERE id = ANY(%s) AND alias_name IS NOT NULL", (list(of),))
    for alias, *address in cr.fetchall() + [
            [r.get(c) for c in columns] for r in kept.rows("mail_alias")
            if r["id"] in of and r.get("alias_name")]:
        folder = env["dms.directory"].browse(tree.made.get(of[alias]))
        seen["address"] += not (folder and folder._pan_adopt_address(alias, *address))


def linked_records(rows):
    """{(model, id)} of the records files were about that are still there."""
    wanted = sorted({(r["res_model"], r["res_id"]) for r in rows if r.get("res_id")
                     and r.get("res_model") in env and r["res_model"] not in PARKED})
    return {(m, i) for m, group in groupby(wanted, key=lambda pair: pair[0])
            for i in kept.alive(m, [i for _m, i in group])}


def load_files(rows, tree, tagged, shared, old):
    """Create the files of `rows`; {old id: new id}. Contents move by SQL: none is read."""
    cr.execute("SELECT id, name, type, url FROM ir_attachment WHERE id = ANY(%s)",
               ([r["attachment_id"] for r in rows if r.get("attachment_id")],))
    found = {a[0]: dict(zip(("id", "name", "type", "url"), a, strict=True)) for a in cr.fetchall()}
    records = linked_records(rows)
    partners = kept.alive("res.partner", {r.get("partner_id") for r in rows})
    keep, vals_list = [], []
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
            seen["wider"] += not people.all_read(folder_spec, spec)
        else:
            folder = tree.alive_above(row.get("folder_id")) or {}
            only_for = own_only(folder, folder_spec, people.owner(row.get("owner_id")))
        name = clean(kept.text(row.get("name")) or att.get("name") or url, "File")
        record, partner = (row.get("res_model"), row.get("res_id")), row.get("partner_id")
        in_trash = (tree.rows.get(row.get("folder_id")) or {}).get("active") is False
        vals_list.append({
            "name": names.add(("file", directory), name, split=True), "directory_id": directory,
            "active": row.get("active") is not False and not in_trash,
            "attachment_id": False, "pan_url": url, "tag_ids": [(6, 0, tagged(row["id"]))],
            "pan_owner_id": people.owner(row.get("owner_id")),
            "pan_partner_id": partner if partner in partners else False,
            "pan_record_ref": f"{record[0]},{record[1]}" if record in records else False,
            "locked_by": row.get("lock_uid") if row.get("lock_uid") in people.all else False,
            "pan_access_group_ids": [(6, 0, only_for)],
        })
        keep.append((row, att.get("id")))
    files = env["dms.file"].create(vals_list)
    kept.stamp(files, [row for row, _attachment in keep])
    for file, (_row, attachment) in zip(files, keep, strict=True):
        if attachment:
            file._pan_adopt_attachment(attachment, from_models=PARKED)
    return {row["id"]: f.id for (row, _a), f in zip(keep, files, strict=True)}


def load_rights(rows, shared, old):
    """Before 18.0 a folder without groups was for who had the app, so nobody else gets it.
    Since 18.0 a folder says itself who opens it: who had something there keeps the app."""
    managers, users = rights.had(rights.manager) & people.active - {1}, rights.had(rights.user)
    if not old:
        users |= {r.get("owner_id") for r in rows}
        users |= {u for view, edit in shared.values() for u in view | edit}
    for group, uids in ((rights.user, users & people.active - {1}), (rights.manager, managers)):
        env["res.groups"].browse(group).write({"user_ids": [(4, u) for u in sorted(uids)]})
    if managers:
        kept.note(f"Documents: {len(managers)} people managed Documents and still do. A manager "
                  "can open any folder: they can change who is in its access groups.")


def main(tagged):
    cr.execute(f"SELECT name, id FROM {kept.SCHEMA}.carried")
    done = set(cr.fetchall())
    old, this = kept.has("documents_folder"), "documents_document"
    rows = [r for r in kept.rows(this) if (this, r["id"]) not in done]
    shared = access_rows()
    load_rights(rows, shared, old)
    stars = kept.pairs("documents_document_res_users_rel", "documents_document_id", "res_users_id")
    folders = [r for r in old_folders() if ("documents_folder", r["id"]) not in done] if old else []
    if not old:
        folders = [dict(r, spec=spec_of(r, shared), tags=tagged(r["id"]),
                        stars=[u for u in stars.get(r["id"], []) if u in people.all])
                   for r in rows if r.get("type") == "folder" and not r.get("shortcut_document_id")]
    documents = [r for r in rows
                 if old or r.get("type") != "folder" or r.get("shortcut_document_id")]
    files = [r for r in documents if not r.get("shortcut_document_id")
             and "spreadsheet" not in (r.get("handler") or "")]
    seen["star"] = sum(r["id"] in stars for r in files)
    seen["shortcut"] = sum(bool(r.get("shortcut_document_id")) for r in documents)
    seen["spreadsheet"] = len(documents) - len(files) - seen["shortcut"]
    if not (folders or files):
        return
    tree = Tree(folders)
    load_addresses(tree)
    kept.chatter("documents.folder" if old else "documents.document", "dms.directory", tree.made)
    kept.carried("documents_folder" if old else this, tree.made)
    made = {}
    for i in range(0, len(files), BATCH):
        ids = load_files(files[i:i + BATCH], tree, tagged, shared, old)
        # The small picture Documents had made of a PDF or an image is dms's preview.
        cr.execute("SELECT res_id, id FROM ir_attachment WHERE res_model IN %s AND res_field = "
                   "'thumbnail' AND res_id = ANY(%s)", (PARKED, list(ids)))
        for old_id, attachment in cr.fetchall():
            env["dms.file"].browse(ids[old_id])._pan_adopt_preview(attachment)
        kept.chatter("documents.document", "dms.file", ids)
        kept.carried(this, ids)
        made.update(ids)
    kept.carried("documents_access", [
        r["id"] for r in kept.rows("documents_access")
        if not r.get("expiration_date") and people.of_partner.get(r["partner_id"])
        and (r["document_id"] in made or r["document_id"] in tree.made)])
    seen["link"] = len(kept.rows("documents_share")) + sum(
        (r.get("access_via_link") or "none") != "none" for r in rows)
    for key in filter(seen.get, NOTES):
        kept.note("Documents: " + NOTES[key].format(seen[key]))


NOTES = {
    "link": "{} folders or files were shared by link. Those links stopped working: share again.",
    "wider": "{} files were open to people who cannot open their folder. Those no longer see them.",
    "narrow": "{} files were open to fewer people than their folder. They still are: see Only for.",
    "expiring": "{} times someone had access until a date. Not carried over: it would not end.",
    "no_login": "{} times something was shared with a contact without a login. Not carried over.",
    "closed": "{} folders or files were open to nobody by name. Only administrators open them.",
    "path": "{} folders are open to people who cannot open the folder above. They see its name.",
    "old_access": "the access of {} folders could not be read in full. Fewer people open them now.",
    "company": "{} folders or files of one company were in a folder of all. They stand apart now.",
    "trash": "{} folders in the trash are not made again. Their files are archived one level up.",
    "address": "the mail address of {} folders is not carried over: it is in use here.",
    "shortcut": "{} shortcuts are not carried over. What they point to is.",
    "spreadsheet": "{} spreadsheets are not carried over as files.",
    "empty": "{} requests for a file, or files without content, are not carried over.",
    "star": "{} files had a star. Files have no star here, folders do.",
}

main(load_tags())
