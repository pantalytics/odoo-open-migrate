"""Enterprise PLM into Open PLM (`pan_plm`): what it is set up with, and the versions.

    mrp_eco_type, mrp_eco_tag                         pan.plm.type with its address, pan.plm.tag
    mrp_eco_stage                                     pan.plm.stage, over the ones the app came with
    mrp_eco_approval_template                         pan.plm.role: who approves in a stage
    version, previous_bom_id of a bill of materials   pan_version, pan_previous_bom_id
    version of a product                              pan_version
    the rights of PLM                                 the app's own user and manager

The engineering changes are in plm_changes.py, after this one. It goes in with SQL (direct.py):
nothing here starts, approves or applies a change.
"""

STAGE, ROLE = "pan.plm.stage", "pan.plm.role"
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
APPROVAL = {"mandatory": True, "optional": False, "comment": False}
direct = Direct(kept, "PLM", """
address|{} types of engineering changes had an email address that something else has now. Give them
 another one.
stage|{} stages of engineering changes that came with the app were replaced by yours.
unused|{} stages had no type and no change. Here such a stage is for every type, so they are in the
 export only.
tag|{} tags of engineering changes had the name of another one. They are one tag now.
word|{} approval roles had a kind we do not know. They are not required here.
nobody|{} approval roles have nobody left who can approve. Choose somebody on the stage.
user|{} people who used PLM are not in it here: the app would give them rights that they do not have
 now. Give them the right by hand.
""")  # fmt: skip


def load_types():
    rows = kept.rows("mrp_eco_type")
    model = env["ir.model"]._get_id("pan.plm.change")
    aliases = env["mail.alias"].sudo().create([{"alias_model_id": model} for _row in rows])
    alias_of = dict(zip((r["id"] for r in rows), aliases.ids, strict=True))

    def more(row):
        return {
            "sequence": row.get("sequence") or 0,
            "color": row.get("color") or 0,
            "alias_id": alias_of[row["id"]],
        }

    own = direct.starters("pan_plm", "pan.plm.type")
    replaced = own.alias_id
    ids = direct.named("mrp_eco_type", "pan.plm.type", more, own.ids)
    env.invalidate_all()
    for kind in env["pan.plm.type"].browse(ids.values()):
        kind.alias_id.sudo().write(kind._alias_get_creation_values())
    used = env["pan.plm.type"].search([]).alias_id
    (replaced - used).sudo().unlink()
    direct.addresses("mrp_eco_type", "pan.plm.type", ids)
    return ids


def types_of():
    """{stage: its types}. A stage is with a type on both sides, and either may have the rows."""
    found = {s: set(ids) for s, ids in kept.linked("mrp.eco.stage", "type_ids").items()}
    for kind, stages in kept.linked("mrp.eco.type", "stage_ids").items():
        for stage in stages:
            found.setdefault(stage, set()).add(kind)
    return found


def load_stages(types):
    """A stage without a type was in no list of Enterprise's; here it is for every type, with its
    approvals. It gets the types of the changes that are in it."""
    linked, rows = types_of(), direct.in_order(kept.rows("mrp_eco_stage"))
    for change in kept.rows("mrp_eco"):
        stage = change.get("stage_id")
        if stage and change.get("type_id") in types and not linked.get(stage):
            loose.setdefault(stage, set()).add(change["type_id"])
    linked = {**linked, **loose}
    here = [r for r in rows if linked.get(r["id"])]
    direct.add("unused", len(rows) - len(here))
    vals = [
        {
            "name": direct.words_of(row.get("name")) or direct.words_of(f"Stage {row['id']}"),
            "sequence": row.get("sequence") or 0,
            "fold": bool(row.get("folded")),
            "description": direct.words_of(row.get("description")),
            "allow_apply": bool(row.get("allow_apply_change")),
            "is_final": bool(row.get("final_stage")),
            "allow_own_approval": True,
            **direct.log(row),
        }
        for row in here
    ]
    own = direct.starters("pan_plm", STAGE)
    new = direct.insert("pan_plm_stage", vals, own.ids)
    ids = dict(zip((r["id"] for r in here), new, strict=True))
    if ids:
        direct.add("stage", len(own))
        direct.retire("pan_plm", own - own.browse(new), min(new))
    pairs = {(ids[s], types.get(t)) for s, found in linked.items() if s in ids for t in found}
    direct.link(STAGE, "type_ids", {p for p in pairs if p[1]})
    kept.moved("mrp.eco.stage", STAGE, ids)
    kept.carried("mrp_eco_stage", ids)
    return ids


def load_roles(stages):
    rows = [r for r in kept.rows("mrp_eco_approval_template") if r.get("stage_id") in stages]
    table = "mrp_eco_approval_template"
    vals = [
        {
            "name": direct.words_of(row.get("name")) or direct.words_of(f"Role {row['id']}"),
            "sequence": 10 if row.get("sequence") is None else row["sequence"],
            "stage_id": stages[row["stage_id"]],
            "is_required": direct.word(table, row, "approval_type", APPROVAL, False),
            **direct.log(row),
        }
        for row in rows
    ]
    new = direct.insert("pan_plm_role", vals)
    ids = dict(zip((r["id"] for r in rows), new, strict=True))
    linked = kept.linked("mrp.eco.approval.template", "user_ids")
    people = {r: [u for u in linked.get(r, []) if direct.user(u)] for r in ids}
    direct.link(ROLE, "user_ids", {(ids[r], u) for r, found in people.items() for u in found})
    direct.add("nobody", sum(not found for found in people.values()))
    kept.moved("mrp.eco.approval.template", ROLE, ids)
    direct.carried(table, ids)


def load_versions():
    if "version" in kept.columns("mrp_bom"):
        rows = kept._from("mrp_bom")
        cr.execute(
            f"UPDATE mrp_bom b SET pan_version = k.version FROM {rows} k "
            "WHERE k.id = b.id AND k.version IS NOT NULL RETURNING b.id"
        )
        kept.carried("mrp_bom", [i for (i,) in cr.fetchall()])
        if "previous_bom_id" in kept.columns("mrp_bom"):
            cr.execute(
                f"UPDATE mrp_bom b SET pan_previous_bom_id = o.id FROM {rows} k, mrp_bom o "
                "WHERE k.id = b.id AND o.id = k.previous_bom_id"
            )
    if "version" in kept.columns("product_template"):
        cr.execute(
            f"UPDATE product_template p SET pan_version = k.version "
            f"FROM {kept._from('product_template')} k WHERE k.id = p.id AND k.version IS NOT NULL "
            "RETURNING p.id"
        )
        kept.carried("product_template", [i for (i,) in cr.fetchall()])
    env.invalidate_all()


loose = {}
if kept.has("mrp_eco_type") and direct.once("plm.settings"):
    load_roles(load_stages(load_types()))
    direct.tags("mrp_eco_tag", "pan.plm.tag")
    load_versions()
    direct.access(
        "pan_plm",
        {"mrp_plm.group_plm_manager": "group_manager", "mrp_plm.group_plm_user": "group_user"},
    )
    env.invalidate_all()
    direct.say()
