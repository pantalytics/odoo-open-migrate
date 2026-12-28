env = env(context=dict(env.context, active_test=False))
Folder, File = env["dms.directory"], env["dms.file"]
rowan, sky, robin, bo, ada = (env["res.users"].browse(i) for i in range(9001, 9006))


def folder(name):
    found = Folder.search([("name", "=", name)])
    if name == "Finance":  # the second company's file of it stands apart
        assert len(found) == 2
        found = found.filtered(lambda f: not f.storage_id.company_id)
    assert len(found) == 1, (name, found.mapped("complete_name"))
    return found


def sees(user, records):
    model = env[records._name].with_user(user)
    return set(model.search([("id", "in", records.ids)]).mapped("name"))


# the tree
finance, bills, hr = folder("Finance"), folder("Bills - 2025"), folder("HR")
assert (
    finance.is_root_directory
    and finance.storage_id == Folder.search([("pan_role", "=", "company")]).storage_id
)
assert bills.parent_id == finance and bills.pan_owner_id == sky
assert bills.tag_ids.mapped("name") == ["2025"] and bills.user_star_ids == rowan
assert str(finance.create_date) == "2023-05-02 08:00:00" and finance.create_uid == rowan
assert folder("Holiday").parent_id == folder("My Drive (Rowan Clerk)")
assert folder("Second").storage_id.company_id.id == 9020
assert not Folder.search([("name", "=", "Old")])
assert finance.alias_name == "bills-in" and finance.alias_process == "files"
assert finance.alias_id.alias_model_id.model == "dms.directory"

# the files: nothing copied, nothing changed
first = File.search([("name", "=", "invoice.txt"), ("directory_id", "=", bills.id)])
second = File.search([("name", "=", "invoice(1).txt"), ("directory_id", "=", bills.id)])
import base64  # noqa: E402

assert (
    base64.b64decode(first.content) == b"bill one"
    and base64.b64decode(second.content) == b"bill two"
)
main = env["ir.attachment"].search(
    [("res_model", "=", "dms.file"), ("res_id", "=", first.id), ("res_field", "=", "content_file")]
)
assert main.id == 7020 and not main.public and main.db_datas == b"bill one"
assert second.attachment_id.id == 7021 and second.attachment_id.res_model == "res.partner"
assert second.pan_record_ref == env["res.partner"].browse(9010)
assert first.size == 8 and first.extension == "txt" and first.mimetype == "text/plain"
assert first.pan_partner_id.id == 9010 and first.pan_owner_id == rowan and first.locked_by == sky
assert set(first.tag_ids.mapped("name")) == {"To Validate", "2025"}
if "nl_NL" in dict(env["res.lang"].get_installed()):
    assert first.tag_ids.with_context(lang="nl_NL").filtered(lambda t: t.name == "Te valideren")
assert first.message_ids.filtered(lambda m: "Paid?" in m.body).author_id.id == 9002
assert len(hr.message_ids) == 1
old = env["ir.attachment"].search([("res_model", "=", "dms.file"), ("res_id", "=", first.id)])
assert 7040 in old.ids and {"image_1920", "image_128"} <= set(
    env["ir.attachment"]
    .search([("res_model", "=", "dms.file"), ("res_id", "=", first.id), ("res_field", "!=", False)])
    .mapped("res_field")
)
link = File.search([("name", "=", "Handbook")])
assert link.pan_url == "https://docs.example.com/handbook"
gone = File.search([("name", "=", "gone.txt")])
assert (
    not gone.active and gone.directory_id == finance and base64.b64decode(gone.content) == b"gone"
)
same = File.search([("name", "=", "same.txt")])
assert (
    base64.b64decode(same.content) == b"gone" and not same.pan_owner_id and not same.pan_partner_id
)
two = File.search([("name", "=", "two.txt")])
assert two.storage_id.company_id.id == 9020 and two.directory_id.name == "Finance"
assert File.search_count([]) == 12, File.search([]).mapped("name")

# who sees what: never more than before
folders = finance | bills | hr | folder("Holiday") | folder("Locked room") | folder("Second")
assert sees(rowan, folders) == {"Finance", "Bills - 2025", "Holiday"}, sees(rowan, folders)
assert sees(sky, folders) == {"Finance", "Bills - 2025", "HR", "Second", "Holiday"}
assert sees(robin, folders) == {"Finance", "Bills - 2025", "Holiday"}, sees(robin, folders)
files = File.search([])
assert sees(rowan, files) == {
    "invoice.txt",
    "invoice(1).txt",
    "salary.txt",
    "Handbook",
    "private.txt",
    "same.txt",
    "gone.txt",
    "read-only.txt",
}, sees(rowan, files)
assert "salary.txt" not in sees(sky, files) and "private.txt" not in sees(sky, files)
assert "contract.txt" in sees(sky, files) and "contract.txt" not in sees(robin, files)
look = File.search([("name", "=", "read-only.txt")])  # in Rowan's folder, but only to read
assert not look.with_user(rowan).has_access("write")
assert not look.with_user(rowan).has_access("unlink") and look.with_user(sky).has_access("write")
assert not bills.with_user(robin).has_access("write") and bills.with_user(sky).has_access("write")

# shared until a date, and with a contact without a login: by name, and never more than before
Access = env["pan.documents.access"]
until = Access.search([("directory_id", "!=", False)])
assert until.directory_id == folder("Holiday") and until.partner_id == sky.partner_id
assert str(until.expiration_date) == "2090-01-01 00:00:00" and until.role == "view"
guest = Access.search([("file_id", "!=", False)])  # not the folder: it has files they never saw
assert guest.file_id == first and guest.partner_id.id == 9010 and guest.role == "edit"
assert any("2 folders were shared that way" in n for n in said), said
until.expiration_date = "2020-01-01"
assert "Holiday" not in sees(sky, folders), "the end date counts"
until.expiration_date = "2090-01-01"
assert first.pan_star_user_ids == rowan
short = File.search([("pan_shortcut_id", "!=", False)])
assert short.pan_shortcut_id == first and short.directory_id == finance and short.name
assert base64.b64decode(short.content) == b"bill one"
assert gone.pan_trash_date and not same.pan_trash_date

# an administrator is an internal user too, and the manager opens nothing by that
assert sees(ada, folders) == {"Finance", "Bills - 2025", "Locked room"}, sees(ada, folders)
assert sees(bo, folders) == {"Finance", "Bills - 2025"}, sees(bo, folders)
assert "contract.txt" not in sees(ada, files) | sees(bo, files)
user, manager = env.ref("dms.group_dms_user"), env.ref("dms.group_dms_manager")
assert (rowan | sky | robin) <= user.user_ids and not (rowan | sky | robin) & manager.user_ids
assert bo in manager.user_ids and ada not in (user | manager).all_user_ids
assert finance.with_user(bo).has_access("unlink") and not bills.with_user(bo).has_access("write")

# a file that is someone else's attachment as well: deleting it here leaves that alone
with env.cr.savepoint():
    second.with_user(sky).check_access("read")
    second.sudo().unlink()
    assert env["ir.attachment"].browse(7021).exists().res_model == "res.partner"
    gone.unlink()
    assert base64.b64decode(same.content) == b"gone"

# someone goes on working: a new file in a folder they may write in
new = File.with_user(rowan).create(
    {"name": "new.txt", "directory_id": finance.id, "content": base64.b64encode(b"x")}
)
assert new.pan_owner_id == rowan and "new.txt" in sees(robin, new.sudo())
new.with_user(sky).write({"name": "newer.txt"})
# Sky's folder, Rowan's file, and only Rowan could change it
assert first.with_user(sky).has_access("read") and not first.with_user(sky).has_access("write")
assert not env["mail.mail"].search([("model", "in", ("dms.file", "dms.directory"))])
env.cr.rollback()
