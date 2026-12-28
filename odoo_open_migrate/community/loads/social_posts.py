"""Posts into Open Social (`pan_social`): what was posted as history, what was planned as a draft.

Nothing goes out: accounts and their access do not come along. The line of a post per account has
its last figures.
"""

env = env(context={**env.context, "active_test": False}, su=True)
cr = env.cr
WHAT = "Social posts"
direct = Direct(kept, WHAT, "")
POSTED, NOT = ("posted",), ("draft", "scheduled", "posting")


def accounts(model):
    """{old id: (name, platform)}: only what they are called."""
    table = (model or "").replace(".", "_")
    if not kept.has(table):
        return {}
    shape = Shape(table, "Social accounts")
    name = shape.column("char", "Name", "Account Name")
    media = shape.column("many2one", "Social Media")
    said = {n: rel for n, _t, rel, _l in shape.fields}.get(media)
    rows = kept.rows(table)
    called = kept.called(said, [r[media] for r in rows]) if media and said else []
    platform = dict(zip([r["id"] for r in rows if media and r[media]], called, strict=False))
    return {r["id"]: (r.get(name) or "", platform.get(r["id"]) or "") for r in rows}


def lines(model, new, posts):
    """What a post was on one account."""
    cr.execute(
        f"SELECT t.name FROM {kept.SCHEMA}.tables t "
        f"JOIN {kept.SCHEMA}.fields f ON f.model = t.model "
        "WHERE t.kind = 'table' AND f.ttype = 'many2one' AND f.relation = %s",
        (model,),
    )
    found = []
    for (name,) in cr.fetchall():
        shape = Shape(name, "Posts per account")
        if shape.column("many2one", "Social Account"):
            found.append(shape)
    if len(found) != 1:
        kept.note("Posts per account: not recognised. Their figures are in the export only.")
        return
    [shape] = found
    of = shape.column("many2one", relation=model)
    at = shape.column("many2one", "Social Account")
    count = {
        ours: shape.column("integer", *labels)
        for ours, labels in {
            "like_count": ("Likes",), "comment_count": ("Comments",), "share_count": ("Shares",),
            "click_count": ("Clicks", "Number of clicks"),
            "impression_count": ("Views", "Impressions"),
        }.items()
    }  # fmt: skip
    link = shape.column("char", "Post Link", "Link")
    shape.rest()
    names = accounts({n: rel for n, _t, rel, _l in shape.fields}[at])
    rows, values = [r for r in kept.todo(shape.table) if r[of] in posts], []
    for r in rows:
        post, (name, platform) = posts[r[of]], names.get(r[at], ("", ""))
        url = str(r.get(link) or "") if link else ""
        values.append({
            "post_id": new[r[of]], "message": post["message"], "state": "posted",
            "published_date": post["published_date"], "pan_history": True, "active": True,
            "pan_account_name": name, "pan_platform": platform or "Other",
            "post_account_url": url if url.startswith("https://") else None,
            **{ours: (r.get(theirs) or 0) if theirs else 0 for ours, theirs in count.items()},
            **direct.log(r),
        })  # fmt: skip
    direct.insert("social_post_account", values)
    kept.carried(shape.table, [r["id"] for r in rows])


def pictures(model, new):
    for old, files in kept.many(model, "ir.attachment").items():
        some = kept.alive("ir.attachment", files) if old in new else ()
        if some:
            env["ir.attachment"].browse(some).write(
                {"res_model": "social.post", "res_id": new[old]}
            )
            direct.link("social.post", "image_ids", {(new[old], i) for i in some})


shape = Shape.find("social", "utm.campaign", "res.company", what=WHAT, own=(("Message",),))
if shape:
    c = shape.ask(
        message=(("text", "char"), ("Message",), None),
        state=("selection", ("Status", "State"), None),
        planned=("datetime", ("Scheduled Date", "Scheduled post date"), None),
        posted=("datetime", ("Published Date",), None),
        campaign=("many2one", (), "utm.campaign"),
        company=("many2one", (), "res.company"),
    )
    shape.rest()
    rows = kept.todo(shape.table)
    campaigns = kept.alive("utm.campaign", {r.get(c["campaign"]) for r in rows})
    companies = kept.alive("res.company", env["res.company"].search([]).ids)
    values, posted = [], {}
    for r in rows:
        done = one_of(r.get(c["state"]), {"posted": POSTED}) is not None
        when = r.get(c["posted"]) or r.get(c["planned"]) or r.get("create_date")
        user = direct.user(r.get("create_uid")) or 1
        value = {
            "message": r.get(c["message"]) or "", "state": "published" if done else "draft",
            "send_post": "now", "published_date": when if done else None,
            "send_post_date": None if done else r.get(c["planned"]),
            "campaign_id": r[c["campaign"]] if r.get(c["campaign"]) in campaigns else None,
            "company_id": r[c["company"]] if r.get(c["company"]) in companies else min(companies),
            "user_id": user, "pan_history": done, "pan_version": 1,
            "active": r.get("active") is not False, **direct.log(r),
        }  # fmt: skip
        values.append(value)
        if done:
            posted[r["id"]] = value
    new = dict(zip([r["id"] for r in rows], direct.insert("social_post", values), strict=True))
    kept.chatter(shape.model, "social.post", new)
    kept.carried(shape.table, new)
    pictures(shape.model, new)
    if new:
        lines(shape.model, new, posted)
        env["social.post"]._pan_history_loaded()
        kept.note(f"{WHAT}: connect your accounts again. {len(new) - len(posted)} were not posted "
                  "yet: they are drafts, and nothing goes out by itself.")  # fmt: skip
else:
    kept.note(f"{WHAT}: their table was not recognised. They are in the export only.")
