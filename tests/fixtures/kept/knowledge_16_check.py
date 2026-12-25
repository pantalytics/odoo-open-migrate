env = env(context=dict(env.context, active_test=False))
Page = env["document.page"]
rowan, sky = env["res.users"].browse(9001), env["res.users"].browse(9002)


def page(name, kind="content"):
    found = Page.search([("name", "=", name), ("type", "=", kind)])
    assert len(found) == 1, (name, Page.search([]).mapped("name"))
    return found


projects, top, bridge = page("Projects"), page("Projects", "category"), page("Bridge")
assert projects.parent_id == bridge.parent_id == top
assert (
    top.parent_id == page("Workspace", "category")
    and page("Shared list").parent_id.name == "Shared"
)
assert f'href="/odoo/document.page/{projects.id}"' in bridge.content, bridge.content
assert "/web/content/7002" in bridge.content
plan = env["ir.attachment"].browse(7002)
assert (plan.res_model, plan.res_id) == ("document.page", bridge.id)
assert plan.with_user(sky).raw == b"plan"
assert str(bridge.content_date) == "2022-11-02 10:00:00" and bridge.content_uid == rowan
assert not page("Archived").active

# who sees what
seen = Page.with_user(sky).search([("type", "=", "content")])
assert set(seen.mapped("name")) == {"Projects", "Bridge", "Shared list", "Archived"}, seen.mapped(
    "name"
)
assert page("Diary") in Page.with_user(rowan).search([])
assert (rowan | sky) <= env.ref("document_page.group_document_editor").user_ids
env.cr.rollback()
