"""Calls, phone servers and phone users into Open Phone (`pan_phone`, on the OCA's `voip_oca`).

A call without a user can only be seen by who may see all calls, which is a right that nobody gets
here. Passwords do not come along: everybody types it again.
"""

env = env(context={**env.context, "active_test": False}, su=True)
cr = env.cr
WHAT = "Calls"
direct = Direct(kept, WHAT, "")
STATE = {
    "missed": ("missed",),
    "rejected": ("reject",),
    "aborted": ("abort", "cancel"),
    "terminated": ("terminat", "done", "ended"),
    "ongoing": ("ongoing", "on going"),
    "calling": ("calling",),
}
WAY = {"incoming": ("incoming",), "outgoing": ("outgoing",)}


def servers():
    """{old id: phone server}"""
    shape = Shape.find("voip", what="Phone servers", own=(("WebSocket",),))
    if not shape:
        kept.note("Phone servers: not recognised in the backup. Enter yours in the settings.")
        return {}, None
    s = shape.ask(
        name=("char", ("Name",), None),
        domain=("char", ("OnSIP Domain", "PBX Server IP"), None),
        socket=("char", ("WebSocket",), None),
    )
    shape.rest()
    rows = kept.todo(shape.table)
    values = [
        {"name": r.get(s["name"]) or "VoIP", "domain": r.get(s["domain"]),
         "ws_server": r.get(s["socket"]), "mode": "test", **direct.log(r)}
        for r in rows
    ]  # fmt: skip
    ids = dict(zip([r["id"] for r in rows], direct.insert("voip_pbx", values), strict=True))
    kept.moved(shape.model, "voip.pbx", ids)
    kept.carried(shape.table, ids)
    if ids:
        kept.note("Phone servers: they are on Test, so a copy never rings. Choose Production "
                  "when you go live.")  # fmt: skip
    return {**direct.map(shape.model), **ids}, shape.model


def people(server, model):
    """The user name at the server. It is on the user, or on the settings of the user."""
    for table in ("res_users_settings", "res_users"):
        shape = Shape(table, "Phone users")
        name = shape.column("char", "VoIP Username", "VoIP username / Extension number", "Username")
        at = shape.column("many2one", relation=model) if model else None
        if not name:
            continue
        done, link = [], "SELECT user_id FROM res_users_settings WHERE id = %s"
        for row in kept.todo(table):
            user = row["id"]
            if table == "res_users_settings":
                cr.execute(link, (row["id"],))
                user = (cr.fetchone() or [None])[0]
            if user in direct.users and row[name]:
                cr.execute(
                    "UPDATE res_users SET voip_username = %s, voip_pbx_id = %s WHERE id = %s",
                    (row[name], server.get(row.get(at)) if at else None, user),
                )
                done.append(row["id"])
        kept.carried(table, done)
        if done:
            kept.note(f"Phone users: {len(done)} have to type their password again.")
        return


def calls(server, model):
    shape = Shape.find("voip", "res.partner", "res.users", what=WHAT, own=(("Phone Number",),))
    if not shape:
        kept.note(f"{WHAT}: their table was not recognised. They are in the export only.")
        return
    c = shape.ask(
        number=("char", ("Phone Number",), None),
        way=("selection", ("Direction",), None),
        state=("selection", ("State", "Status"), None),
        user=("many2one", ("Responsible", "User"), "res.users"),
        partner=("many2one", (), "res.partner"),
        start=("datetime", ("Start Date",), None),
        end=("datetime", ("End Date",), None),
    )
    about = shape.column("char", "Activity Name")
    at = shape.column("many2one", relation=model) if model else None
    shape.rest()
    rows = [r for r in kept.todo(shape.table) if r.get(c["number"])]
    partners = kept.alive("res.partner", {r.get(c["partner"]) for r in rows})
    company = {u.id: u.company_id.id for u in env["res.users"].search([])}
    first = min(env["res.company"].search([]).ids)
    values, odd, nobody = [], 0, 0
    for r in rows:
        start, end = r.get(c["start"]), r.get(c["end"])
        user = r.get(c["user"]) if r.get(c["user"]) in direct.users else None
        state = one_of(r.get(c["state"]), STATE)
        odd += state is None
        nobody += user is None
        if state in (None, "calling", "ongoing"):
            state = "terminated" if end else "aborted"
        partner = r.get(c["partner"]) if r.get(c["partner"]) in partners else None
        hours = max((end - start).total_seconds(), 0) / 3600 if start and end else 0
        values.append({
            "phone_number": r[c["number"]], "type_call": one_of(r.get(c["way"]), WAY),
            "state": state, "user_id": user, "partner_id": partner,
            "pan_company_id": company.get(user, first), "start_date": start, "end_date": end,
            "pan_duration": hours, "activity_name": r.get(about) if about else None,
            "pbx_id": server.get(r.get(at)) if at else None, **direct.log(r),
        })  # fmt: skip
    ids = dict(zip([r["id"] for r in rows], direct.insert("voip_call", values), strict=True))
    kept.moved(shape.model, "voip.call", ids)
    kept.carried(shape.table, ids)
    if odd:
        kept.note(f"{WHAT}: {odd} have a status we do not know.")
    if nobody:
        kept.note(f"{WHAT}: {nobody} have no user here. Only somebody with the right to see all "
                  "calls finds them.")  # fmt: skip


servers_of, server_model = servers()
people(servers_of, server_model)
calls(servers_of, server_model)
env.invalidate_all()
