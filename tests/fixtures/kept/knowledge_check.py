env = env(context=dict(env.context, active_test=False))
Page = env["document.page"]
rowan, sky = env["res.users"].browse(9001), env["res.users"].browse(9002)


def page(name, kind="content"):
    found = Page.search([("name", "=", name), ("type", "=", kind)])
    assert len(found) == 1, (name, Page.search([]).mapped("name"))
    return found


# the tree: a category, and its own text as a page in it
book, text = page("📘 Handbook", "category"), page("📘 Handbook")
hours, office = page("⏰ Opening hours"), page("Office", "category")
assert text.parent_id == book and book.parent_id == page("Workspace", "category")
assert hours.parent_id == office and office.parent_id == book
assert not Page.search([("name", "=", "Office"), ("type", "=", "content")])
assert Page.search_count([]) == 12, Page.search([]).mapped("name")

# text, author, dates, links, files, chatter
assert f'href="/odoo/document.page/{hours.id}"' in text.content, text.content
assert "Nine to five" in hours.content and "script" not in hours.content
assert text.content_uid == sky and str(text.content_date) == "2024-05-02 10:00:00"
assert text.create_uid == rowan and str(text.create_date) == "2023-01-02 09:00:00"
files = env["ir.attachment"].search([("res_model", "=", "document.page")])
assert sorted(files.mapped(lambda f: (f.res_id, f.name))) == sorted(
    [(hours.id, "hours.txt"), (text.id, "cover.txt")]
)
assert not any(files.mapped("public"))
assert "Nice work" in "".join(text.message_ids.mapped("body"))
assert not page("Old plan").active and not hours.company_id

# who sees what, also through the versions
pay, mine, left = page("Salaries"), page("My notes"), page("Left behind")
assert (
    pay.user_ids == sky
    and mine.user_ids == rowan
    and left.groups_id == env.ref("base.group_system")
)
seen = Page.with_user(rowan).search([])
assert mine in seen and hours in seen and not (pay | left) & seen
assert not (pay | mine | left) & Page.with_user(sky).search([]) - pay
versions = env["document.page.history"].with_user(rowan).search([]).page_id
assert hours in versions and mine in versions and not (pay | left) & versions
# a page open to more people than the one above it: they read it, not what is above
pay_day, ada = page("Pay day"), env["res.users"].browse(9004)
assert pay_day in seen and pay_day.parent_id == page("Salaries", "category")
assert page("Salaries", "category") not in seen
assert not (pay | mine) & Page.with_user(ada).search([]) and hours.with_user(ada).content
assert ada in env.ref("document_knowledge.group_document_user").user_ids
assert ada.id not in env.ref("document_page.group_document_manager").all_user_ids.ids
index = book.with_user(rowan).content
assert "Office" in index and "Salaries" not in index, index
assert "Pay day" in page("Salaries", "category").sudo().content
assert not mine.with_user(sky).has_access("read") and not mine.with_user(sky).has_access("write")

# and work goes on
hours.with_user(rowan).content = "<p>Ten to six.</p>"
assert len(hours.history_ids) == 2 and "Ten to six" in hours.with_user(sky).content
assert not env["mail.mail"].search([])
env.cr.rollback()
