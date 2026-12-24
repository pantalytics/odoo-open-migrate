"""Knowledge (Enterprise) to OCA document_page, with document_page_access_group.

Where it goes:
- `knowledge_article` to `document.page`: title with its icon, text, author, dates, chatter and
  files. The text is a version in `document.page.history`, by whoever edited it last.
- The tree: document_page puts pages in categories, and a category has no text of its own. So an
  article with articles under it becomes a category, and its text a page of that name inside it.
  What stood at the top goes in a category Workspace, Shared or Private.
- Access: open to everyone inside the company stays open. Anything else is for the people who
  could read it; when nobody is left, for the settings administrators.
- Links between articles point to the new pages. The cover is a file on the page.
- Articles in the trash come along archived.

document_page keeps the versions of a page readable for all its users, also of a page that is not.
This adds the rule that a version is for who may read the page.

Who had a user group of Knowledge's own keeps the app too. Nobody is made a manager by this: a
manager here opens every page, which nobody could in Knowledge.

Not carried: templates (most are Odoo's own), properties of article items, favourites, the order
by hand (document_page sorts by title), and parts of a text that need the Knowledge app, such as
a list of records. Reading and editing are one per person here, not per article.
"""
# fmt: off

import re

from odoo import Command
from odoo.tools import html_sanitize

BATCH = 1000
LINK = re.compile(r"(?:https?://[^\"'/\s]+)?/(?:knowledge/article|odoo/knowledge)/(\d+)")
ROOTS = {"private": "Private", "shared": "Shared"}
OPEN = ("read", "write")

env = env(
    context=dict(
        env.context, active_test=False, tracking_disable=True, mail_notrack=True,
        mail_create_nolog=True, mail_create_nosubscribe=True, mail_auto_subscribe_no_notify=True,
    )
)
cr = env.cr
Page, History = env["document.page"], env["document.page.history"]


class Access:
    """Who could read and who could edit an article, with what it takes from its parent."""

    def __init__(self, articles):
        self.articles = articles
        users = env["res.users"].search([("share", "=", False), ("active", "=", True)])
        self.everyone = set(users.ids)
        self.users = {}
        for user in users:
            self.users.setdefault(user.partner_id.id, set()).add(user.id)
        self.members, self.outside, self.known = {}, 0, {}
        for row in kept.rows("knowledge_article_member"):
            self.members.setdefault(row["article_id"], {})[row["partner_id"]] = row["permission"]
            self.outside += row["partner_id"] not in self.users and row["permission"] != "none"

    def of(self, article_id):
        """(permission for everyone, {partner: permission}); up the tree without recursion."""
        path, at = [], article_id
        while at in self.articles and at not in self.known and at not in path:
            path.append(at)
            at = self.articles[at].get("parent_id")
        for this in reversed(path):
            row = self.articles[this]
            everyone, people = self.known.get(row.get("parent_id"), ("none", {}))
            own = self.members.get(this, {})
            people = dict(own) if row.get("is_desynchronized") else {**people, **own}
            self.known[this] = (row.get("internal_permission") or everyone, people)
        return self.known[article_id]

    def who(self, article_id, wanted=OPEN):
        """The users with one of these permissions."""
        everyone, people = self.of(article_id)
        found = set(self.everyone) if everyone in wanted else set()
        for partner, permission in people.items():
            users = self.users.get(partner, set())
            found = found | users if permission in wanted else found - users
        return found

    def vals(self, article_id):
        found = self.who(article_id)
        if self.of(article_id)[0] in OPEN and found == self.everyone:
            return {}
        if not found:
            return {"groups_id": [Command.set(env.ref("base.group_system").ids)]}
        return {"user_ids": [Command.set(sorted(found))]}


def title(row):
    return f"{row.get('icon') or ''} {kept.text(row.get('name')) or 'Untitled'}".strip()


def empty(body):
    return not body or not re.sub(r"<(?!img|video|iframe)[^>]*>|&nbsp;|\s", "", body)


def create(vals_list, rows):
    made = []
    for i in range(0, len(rows), BATCH):
        pages = Page.create(vals_list[i:i + BATCH])
        kept.stamp(pages, rows[i:i + BATCH])
        made += pages.ids
    return dict(zip((r["id"] for r in rows), made, strict=True))


def write_texts(rows, pages, target):
    """One version per page, by and at the last edit."""
    users = kept.alive("res.users", {r.get("last_edition_uid") for r in rows}
                       | {r.get("write_uid") for r in rows})
    embedded = 0
    for i in range(0, len(rows), BATCH):
        batch, vals_list = rows[i:i + BATCH], []
        for row in batch:
            body = kept.text(row.get("body")) or ""
            embedded += "data-embedded" in body or "o_knowledge_behavior" in body
            body = LINK.sub(lambda m: f"/odoo/document.page/{target[int(m[1])]}"
                            if int(m[1]) in target else m[0], body)
            body = html_sanitize(body, sanitize_attributes=False, sanitize_form=False)
            vals_list.append({"page_id": pages[row["id"]], "name": "Rev 01", "content": body,
                              "summary": "From Knowledge"})
        made = History.create(vals_list)
        env.flush_all()
        values = []
        for history, row in zip(made, batch, strict=True):
            uid = next((u for u in (row.get("last_edition_uid"), row.get("write_uid"))
                        if u in users), 1)
            at = row.get("last_edition_date") or row.get("write_date") or row.get("create_date")
            values.append((history.id, history.page_id.id, uid, at))
        cr.execute_values(
            "UPDATE document_page_history h SET create_uid = v.uid, write_uid = v.uid, "
            "create_date = v.at::timestamp, write_date = v.at::timestamp "
            "FROM (VALUES %s) AS v(id, page, uid, at) WHERE h.id = v.id", values)
        cr.execute_values(
            "UPDATE document_page p SET history_head = v.id, content_uid = v.uid, "
            "content_date = v.at::timestamp FROM (VALUES %s) AS v(id, page, uid, at) "
            "WHERE p.id = v.page", values)
        env.invalidate_all()
    return embedded


def covers(rows, target):
    """The cover, once for every page that had it, as a file on the page."""
    old = {c["id"]: c["attachment_id"] for c in kept.rows("knowledge_cover")}
    wanted = [(target[r["id"]], old[r["cover_image_id"]]) for r in rows
              if r.get("cover_image_id") in old]
    columns = [f.name for f in env["ir.attachment"]._fields.values()
               if f.store and f.column_type and f.name != "id"]
    new = {"res_model": "'document.page'", "res_id": "v.page", "res_field": "NULL",
           "public": "false", "access_token": "NULL"}
    if wanted:
        cr.execute_values(
            f"INSERT INTO ir_attachment ({', '.join(columns)}) "
            f"SELECT {', '.join(new.get(c, 'a.' + c) for c in columns)} "
            "FROM ir_attachment a JOIN (VALUES %s) AS v(page, id) ON v.id = a.id", wanted)
    kept.carried("knowledge_cover", old)


def rules():
    """A version of a page is for who may read the page."""
    Rule, name = env["ir.rule"], "Document Page History Access"
    if Rule.search_count([("name", "=", name)]):
        return
    model = env["ir.model"]._get_id("document.page.history")
    made = Rule.create([
        {"name": name, "model_id": model,
         "groups": [Command.link(env.ref("document_knowledge.group_document_user").id)],
         "domain_force": "['|', ('page_id.groups_id', 'in', user.group_ids.ids), '|', "
                         "('page_id.user_ids', 'in', [user.id]), '&', "
                         "('page_id.groups_id', '=', False), ('page_id.user_ids', '=', False)]"},
        {"name": "Document Page History Full Access", "model_id": model,
         "groups": [Command.link(env.ref("document_page.group_document_manager").id)],
         "domain_force": "[(1, '=', 1)]"},
    ])
    kept.made("ir.rule", made.ids, "access to the versions of a page")


def main():
    cr.execute(f"SELECT id FROM {kept.SCHEMA}.carried WHERE name = 'knowledge_article'")
    done = {i for (i,) in cr.fetchall()}
    everything = kept.rows("knowledge_article")
    rows = [r for r in everything if not r.get("is_template") and r["id"] not in done]
    if not rows:
        return
    articles = {r["id"]: r for r in everything}
    access = Access(articles)
    parents = {r["parent_id"] for r in rows if r.get("parent_id")}
    folders = [r for r in rows if r["id"] in parents]
    texts = [r for r in rows if r["id"] not in parents or not empty(kept.text(r.get("body")))]

    roots = {}

    def root(row):
        name = ROOTS.get(row.get("category"), "Workspace")
        if name not in roots:
            roots[name] = Page.create({"name": name, "type": "category", "company_id": False}).id
        return roots[name]

    def vals(row, kind, parent):
        return {"name": title(row), "type": kind, "parent_id": parent, "company_id": False,
                "active": row.get("active") is not False and not row.get("to_delete"),
                **access.vals(row["id"])}

    category = create([vals(r, "category", False) for r in folders], folders)
    for row in folders:
        parent = category.get(row.get("parent_id"))
        Page.browse(category[row["id"]]).parent_id = parent or root(row)
    env.flush_all()
    pages = create([vals(r, "content", category.get(r["id"]) or category.get(r.get("parent_id"))
                         or root(r)) for r in texts], texts)
    target = {**category, **pages}  # where a link, a message or a file goes
    embedded = write_texts(texts, pages, target)
    covers(rows, target)
    kept.chatter("knowledge.article", "document.page", target)
    rules()

    readers = {u for r in rows for u in access.who(r["id"])}
    readers |= access.everyone & {
        m["uid"] for m in kept.rows("res_groups_users_rel", order="uid")
        if m["group_name"].startswith("knowledge.")}
    editors = {u for r in rows for u in access.who(r["id"], ("write",))}
    env.ref("document_knowledge.group_document_user").write(
        {"user_ids": [Command.link(u) for u in sorted(readers - {1})]})
    env.ref("document_page.group_document_editor").write(
        {"user_ids": [Command.link(u) for u in sorted(editors - {1})]})
    kept.carried("knowledge_article", target)
    kept.carried("knowledge_article_member", [
        m["id"] for m in kept.rows("knowledge_article_member") if m["article_id"] in target])

    closed = sum(bool(access.vals(r["id"])) for r in rows)
    fixed = sum(bool(access.who(r["id"]) - access.who(r["id"], ("write",))) for r in rows)
    left = sum(not access.who(r["id"]) for r in rows)
    above = sum(bool(access.who(r["id"]) - access.who(r["parent_id"]))
                for r in rows if r.get("parent_id") in category)
    items = sum(bool(r.get("is_article_item") and r.get("article_properties")) for r in rows)
    templates = sum(bool(r.get("is_template")) for r in everything)
    for count, text in (
        (closed, "{} articles were not open to everyone. They are for the same people here. The "
                 "managers of Document Page (Administrator, unless you change it) can open them "
                 "too: OCA's module lets them see every page."),
        (closed, "A new page is open to everyone who has the app, also below one of those {} "
                 "articles. A manager closes it on its Security tab."),
        (left, "{} articles were open to nobody who still works here. Administrators can open "
               "them now."),
        (above, "{} articles are open to people who cannot open the article above. They see its "
                "title, as the category."),
        (items, "{} articles had properties, such as a status or a date. Those are not carried "
                "over."),
        (fixed, "{} articles could be read but not edited by some people. Here a person edits "
                "every page they can read, or none: whoever could edit an article is an Editor."),
        (access.outside, "{} times an article was shared with someone without a login of the "
                         "company, such as a portal user. They can no longer open it."),
        (embedded, "{} articles have a part that needs the Knowledge app, such as a list of "
                   "records or an index. That part no longer works; the text around it does."),
        (templates, "{} article templates are not carried over."),
        (len(kept.rows("knowledge_article_favorite")), "{} favourites are not carried over."),
    ):
        if count:
            kept.note("Knowledge: " + text.format(count))
    kept.note("Knowledge: pages are sorted by title. The order made by hand is not carried over.")


main()
