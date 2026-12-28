"""What Open Documents keeps beside folders and files, after documents.py.

    access until a date, or of a contact    `pan.documents.access`, a row for one person. On a
    without a login                         folder it opens the files in it too: it is only given
                                            when the person could open each of them before
    the star of a file                      `pan_star_user_ids`, of who can open it
    a shortcut to a file                    a file with `pan_shortcut_id` in the same folder
    a file in the trash                     in the trash here, from today

Nobody is mailed, and a link that was shared stays closed.
"""

from collections import Counter

DONE, TABLE = "documents.more", "documents_document"
NOTES = """
until|{} times something was shared until a date, or with a contact without a login. It is again,
 and the end date counts. A contact without a login gets a link when you press Share.
partly|{} folders were shared that way with somebody who could not open every file in it. They have
 the files they could open, not the folder.
star|{} files have the star they had.
shortcut|{} shortcuts are here again.
folder|{} shortcuts were to a folder, to a file that is not here, or in no folder that is here. They
 are not carried over. What they point to is.
trash|{} files in the trash are in the trash here. They are deleted for good after the days that
 the settings of Documents say, counted from today.
"""
env = env(context={**env.context, "active_test": False, "tracking_disable": True,
                   "mail_create_nosubscribe": True, "mail_create_nolog": True}, su=1)  # fmt: skip
cr, count = env.cr, Counter()


def map_of(new_model):
    cr.execute(
        f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = 'documents.document' "
        "AND new_model = %s",
        (new_model,),
    )
    return dict(cr.fetchall())


def could_open(row, partner):
    """What this person could do with a document: 0 nothing, 1 look, 2 change."""
    shared = level.get((row["id"], partner), 0)
    login = logins.get(partner)
    if login and login[0] == row.get("owner_id"):
        return 2
    if login and not login[1]:
        shared = max(shared, LEVEL.get(row.get("access_internal"), 0))
    return shared


def shares():
    """Who had access to one folder or file by name, as documents.py could not say it."""
    gone = kept.alive("res.partner", {r["partner_id"] for r in access})
    done = []
    for row in access:
        old, partner = row["document_id"], row["partner_id"]
        if partner not in gone or (not row.get("expiration_date") and partner in logins):
            continue
        role = LEVEL[row["role"]]
        if old in folders:
            inside = [could_open(f, partner) for f in within.get(folders[old], [])]
            role = min([role, *inside])
            if not role:
                count["partly"] += 1
                continue
            target = {"directory_id": folders[old]}
        elif old in files:
            target = {"file_id": files[old]}
        else:
            continue
        env["pan.documents.access"].create({
            **target, "partner_id": partner, "role": "edit" if role == 2 else "view",
            "expiration_date": row.get("expiration_date") or False,
        })  # fmt: skip
        done.append(row["id"])
    kept.carried("documents_access", done)
    count["until"] = len(done)


def stars():
    wanted = kept.pairs("documents_document_res_users_rel", "documents_document_id", "res_users_id")
    there = kept.alive("res.users", {u for some in wanted.values() for u in some})
    for old, some in wanted.items():
        if old in files:
            file = env["dms.file"].browse(files[old])
            fans = env["res.users"].browse([u for u in some if u in there]).filtered("active")
            fans = fans.filtered(lambda u, f=file: f.with_user(u)._filtered_access("read"))
            file.pan_star_user_ids = fans
            count["star"] += bool(fans)


def shortcuts():
    done = []
    for row in documents.values():
        to = row.get("shortcut_document_id")
        if not to:
            continue
        original = env["dms.file"].browse(files.get(to, []))
        folder = folders.get(row.get("folder_id"))
        if not original or not folder or row.get("active") is False:
            count["folder"] += 1
            continue
        name = env["pan.documents.setup"]._pan_clean_name(kept.text(row.get("name")), original.name)
        made = env["dms.file"].with_context(pan_free_names=True).create({
            "name": name, "directory_id": folder, "pan_shortcut_id": original.id,
        })  # fmt: skip
        kept.stamp(made, [row])
        kept.moved("documents.document", "dms.file", {row["id"]: made.id})
        done.append(row["id"])
    kept.carried(TABLE, done)
    count["shortcut"] = len(done)


def trash():
    thrown = [files[i] for i, r in documents.items() if r.get("active") is False and i in files]
    cr.execute(
        "UPDATE dms_file SET pan_trash_date = %s WHERE id = ANY(%s) AND NOT active "
        "AND pan_trash_date IS NULL",
        (env.cr.now().replace(microsecond=0), thrown),
    )
    count["trash"] = cr.rowcount
    env.invalidate_all()


LEVEL = {"view": 1, "edit": 2}
cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", (DONE,))
if not cr.fetchall() and "shortcut_document_id" in kept.columns(TABLE):
    folders, files = map_of("dms.directory"), map_of("dms.file")
    documents = {r["id"]: r for r in kept.rows(TABLE)}
    old_of = {new: old for old, new in files.items()}
    within = {}
    for file in env["dms.file"].browse(old_of):
        within.setdefault(file.directory_id.id, []).append(documents[old_of[file.id]])
    logins = {u.partner_id.id: (u.id, u.share) for u in env["res.users"].search([])}
    now = env.cr.now()
    access = [r for r in kept.rows("documents_access") if r.get("role") and (
        not r.get("expiration_date") or r["expiration_date"] > now)]  # fmt: skip
    level = {(r["document_id"], r["partner_id"]): LEVEL[r["role"]] for r in access}
    shares()
    stars()
    shortcuts()
    trash()
    for entry in NOTES.replace("\n ", " ").strip().splitlines():
        key, text = entry.split("|")
        if count[key]:
            kept.note(f"Documents: {text.format(count[key])}")
    kept.carried(DONE, [1])
