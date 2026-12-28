"""What Open Sign asks and does around a signature, after sign.py.

the extra step of a role        `pan_extra_auth`, when that step is here: a code by SMS
the page to go to after it      `pan_redirect_url` of a template and of a request
who got a copy                  `pan_cc_ids` of a request
"""

DONE = "sign.more"
env = env(context={**env.context, "active_test": False, "tracking_disable": True}, su=True)
cr = env.cr


def map_of(model):
    cr.execute(f"SELECT old, new FROM {kept.SCHEMA}.moved WHERE model = %s", (model,))
    return dict(cr.fetchall())


def roles():
    Role = env["sign.oca.role"]
    here = dict(Role._fields["pan_extra_auth"]._description_selection(env))
    have, asked, gone = {r.name: r for r in Role.search([])}, 0, 0
    for row in kept.rows("sign_item_role"):
        role, step = have.get(kept.text(row["name"])), row.get("auth_method")
        if role and step in here:
            role.pan_extra_auth, asked = step, asked + 1
        elif role and step:
            gone += 1
    if asked:
        kept.note(f"Sign: {asked} roles ask for a code by SMS before signing, as before. A text "
                  "message costs credits.")  # fmt: skip
    if gone:
        kept.note(f"Sign: {gone} roles asked for an extra step that is not here. They sign without "
                  "it: look at them before you send.")  # fmt: skip


def pages():
    odd = 0
    for table, model in (("sign_template", "sign.oca.template"), ("sign_request", REQUEST)):
        for row in kept.rows(table):
            url = (row.get("redirect_url") or "").strip()
            if url and row["id"] in new[model]:
                if url.startswith("https://"):
                    env[model].browse(new[model][row["id"]]).pan_redirect_url = url
                else:
                    odd += 1
    if odd:
        kept.note(f"Sign: {odd} templates or requests went to a page without https after signing. "
                  "That page is left out.")  # fmt: skip


def copies():
    """Who got a copy still sees it in the request. Nobody is mailed."""
    of = {r: p for r, p in kept.many("sign.request", "res.partner").items() if r in new[REQUEST]}
    there = kept.alive("res.partner", {p for some in of.values() for p in some})
    for old, some in of.items():
        env[REQUEST].browse(new[REQUEST][old]).pan_cc_ids = [
            (6, 0, [p for p in some if p in there])
        ]


cr.execute(f"SELECT 1 FROM {kept.SCHEMA}.carried WHERE name = %s", (DONE,))
if not cr.fetchall() and kept.has("sign_template"):
    REQUEST = "sign.oca.request"
    new = {"sign.oca.template": map_of("sign.template"), REQUEST: map_of("sign.request")}
    roles()
    pages()
    copies()
    kept.carried(DONE, [1])
