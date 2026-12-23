# After refs.py, and the last. The website and the portal are asked for their pages as a browser
# would, inside this process: no port is opened. Nothing a page writes is kept.
MOST_PAGES = 300
PORTAL = ("/my", "/my/orders", "/my/quotes", "/my/invoices", "/my/tasks", "/my/projects",
          "/my/purchase", "/my/tickets", "/my/timesheets", "/my/account")  # fmt: skip


def pages():
    from odoo.http import root
    from odoo.sql_db import Cursor
    from werkzeug.test import Client

    urls = ["/", "/web/login"]
    if "website.page" in env:
        cr.execute("SELECT url FROM website_page WHERE is_published AND url LIKE '/%' ORDER BY id")
        urls += [u for (u,) in cr.fetchall()]
        cr.execute("SELECT url FROM website_menu WHERE url LIKE '/_%' AND url NOT LIKE '%#%'")
        urls += [u for (u,) in cr.fetchall()]
    urls = list(dict.fromkeys(urls))[:MOST_PAGES]
    cr.commit()
    real = Cursor.commit

    def commit(self):
        self.flush()
        self.clear()

    Cursor.commit = commit
    try:
        client = Client(root)
        broken = [{"url": u, "who": "visitor"} for u in urls if fails(client, u, {})]
        portal = portal_cookie(root) if "website.page" in env else None
        if portal:
            broken += [{"url": u, "who": "portal"} for u in PORTAL if fails(client, u, portal)]
        out["pages"] = broken
        out["looked"]["pages"] = len(urls) + (len(PORTAL) if portal else 0)
    finally:
        Cursor.commit = real


def fails(client, url, headers):
    answer = client.get(url, headers={"Host": "localhost", **headers}, follow_redirects=False)
    status = answer.status_code
    answer.close()
    return status >= 500


def portal_cookie(root):
    """Signed in as a portal user who has something to see, as Odoo's own tests do it."""
    from odoo.service import security

    cr.execute(
        "SELECT u.id, u.login FROM res_users u JOIN res_groups_users_rel r ON r.uid = u.id "
        "JOIN ir_model_data d ON d.model = 'res.groups' AND d.res_id = r.gid "
        "WHERE d.module = 'base' AND d.name = 'group_portal' AND u.active ORDER BY u.id LIMIT 1"
    )
    user = cr.fetchone()
    if not user:
        return None
    session = root.session_store.new()
    session.update({"db": cr.dbname, "uid": user[0], "login": user[1], "context": {}})
    session.session_token = security.compute_session_token(session, env(user=user[0]))
    root.session_store.save(session)
    return {"Cookie": f"session_id={session.sid}"}


views()
for step in (actions, server_actions, automations, filters, templates, custom_fields, rules,
             windows, reports, aliases, exports):  # fmt: skip
    look(step)
try:  # outside `look`: a page ends the transaction it is in
    pages()
except Exception as exc:
    out.setdefault("not_looked", []).append(f"pages: {type(exc).__name__}")
cr.rollback()
print("OOM screens " + json.dumps(out))
