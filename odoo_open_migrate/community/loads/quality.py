"""Enterprise Quality into Open Quality (`pan_quality`): what it is set up with.

    quality_alert_team           pan.quality.team, with its email address
    quality_alert_stage          pan.quality.alert.stage, over the ones the app came with
    quality_reason, quality_tag  pan.quality.reason, pan.quality.tag
    quality_point                pan.quality.point, also as a step of an operation
    the rights of Quality        the app's own user and manager

A failed check did not hold a transfer or an order back in Enterprise: every control point comes
in with Must Pass off. Kinds of a step the app has no check for (register a component, a
spreadsheet) become an instruction, with their text. The worksheet templates came before this
(quality_sheets.py). The file of an instruction is its worksheet, when it is a PDF.

It goes in with SQL (direct.py): `create` would number every record again. The checks and the
alerts are in quality_checks.py, after this one.
"""

POINT, STAGE = "pan.quality.point", "pan.quality.alert.stage"
env = env(context={**env.context, "active_test": False, "tracking_disable": True})
cr = env.cr
SAME = {n: n for n in ("instructions", "picture", "measure", "print_label")}
SAME |= {"passfail": "pass_fail"}
# The app has no check for these; what they said to do is an instruction.
TOLD = {
    "register_consumed_materials", "register_byproducts", "register_production", "spreadsheet",
    "worksheet",
}  # fmt: skip
OFTEN = {k: k for k in ("all", "random", "periodical", "on_demand")}
UNITS = {k: k for k in ("day", "week", "month")}
PER = {"operation": "operation", "product": "product", "move_line": "line"}
CHOICES = ("picking_type_ids", "product_ids", "product_category_ids", "failure_location_ids")
KNOWN = """id company_id name title sequence active team_id user_id test_type_id test_type
    measure_on measure_frequency_type measure_frequency_value measure_frequency_unit_value
    measure_frequency_unit testing_percentage_within_lot norm norm_unit tolerance_min
    tolerance_max note reason failure_message operation_id worksheet_document
    worksheet_template_id test_report_type
    message_main_attachment_id create_uid create_date write_uid write_date"""
direct = Direct(kept, "Quality", """
address|{} quality teams had an email address that something else has now. Give them another one.
stage|{} stages of quality alerts that came with the app were replaced by yours.
tag|{} quality tags had the name of another one. They are one tag now.
told|{} control points registered a component or a product, or opened a spreadsheet or a worksheet
 without questions. Here they are an instruction, and the shop floor registers the goods itself.
word|{} settings of control points had a value we do not know. They have the app's own here, the
 old ones are in the export.
never|{} control points were asked at random in 0 percent of the cases: here they are On Demand.
sample|{} control points tested 0 percent, or more than all: here they test all.
period|{} control points had no period: here they are asked each time.
limits|{} control points measure with a minimum above the maximum: nothing passes. Correct them.
loose|{} control points have no operation type and no work order operation: they are never asked.
operation|{} control points were a step of an operation that is not there any more. They are
 archived.
user|{} people who used Quality are not in it here: the app would give them rights that they do not
 have now. Give them the right by hand.
""")  # fmt: skip


def load_teams():
    companies = kept.alive("res.company", {r.get("company_id") for r in kept.rows(TEAMS)})

    def more(row):
        return {
            "sequence": 10 if row.get("sequence") is None else row["sequence"],
            "color": row.get("color") or 0,
            "company_id": row["company_id"] if row.get("company_id") in companies else None,
            "active": True,
        }

    own = direct.starters("pan_quality", "pan.quality.team")
    ids = direct.named(TEAMS, "pan.quality.team", more, own.ids)
    direct.addresses(TEAMS, "pan.quality.team", ids)
    return ids


def load_stages(teams):
    def more(row):
        return {
            "sequence": row.get("sequence") or 0,
            "fold": bool(row.get("folded")),
            "done": bool(row.get("done")),
        }

    own = direct.starters("pan_quality", STAGE)
    ids = direct.named("quality_alert_stage", STAGE, more, own.ids)
    if ids:
        direct.add("stage", len(own))
        direct.retire("pan_quality", own - own.browse(ids.values()), min(ids.values()))
    linked = kept.linked("quality.alert.stage", "team_ids")
    pairs = {(ids.get(s), teams.get(t)) for s, found in linked.items() for t in found}
    direct.link(STAGE, "team_ids", {p for p in pairs if all(p)})


def load_reasons():
    own = direct.starters("pan_quality", "pan.quality.reason")
    ids = direct.named(
        "quality_reason", "pan.quality.reason", lambda row: {"sequence": 10}, own.ids
    )
    if ids:
        direct.retire("pan_quality", own - own.browse(ids.values()), min(ids.values()))


def frequency(row):
    """How often, with what the app wants filled in for it."""
    often = direct.word("quality_point", row, "measure_frequency_type", OFTEN, "all")
    unit = direct.word("quality_point", row, "measure_frequency_unit", UNITS, None)
    share = row.get("measure_frequency_value") or 0
    every = row.get("measure_frequency_unit_value") or 0
    if often == "random" and share <= 0:
        often = "on_demand"
        direct.add("never")
    elif often == "random" and share >= 100:
        often = "all"
    elif often == "periodical" and (every <= 0 or not unit):
        often = "all"
        direct.add("period")
    return {
        "frequency": often,
        "frequency_percentage": share if 0 < share <= 100 else 10,
        "frequency_nth": 10,
        "frequency_count": max(every, 1),
        "frequency_unit": unit or "day",
    }


def kind(row):
    said = types.get(row.get("test_type_id"))
    if said == "worksheet" and row.get("worksheet_template_id") in templates:
        return said
    if said in TOLD:
        direct.add("told")
    elif said not in SAME:
        direct.add("word")
        direct.odd.add(("quality_point", row["id"]))
    return SAME.get(said, "instructions")


def point_values(row, choices, there):
    share, test = row.get("testing_percentage_within_lot"), kind(row)
    low, high = row.get("tolerance_min") or 0, row.get("tolerance_max") or 0
    step = row.get("operation_id")
    gone = bool(step) and there is not None and step not in there
    direct.add("sample", share is not None and not 0 < share <= 100)
    direct.add("limits", test == "measure" and low > high)
    direct.add("operation", gone)
    direct.add("loose", not step and not choices["picking_type_ids"].get(row["id"]))
    name = row.get("name") or f"QCP{row['id']:05}"
    values = {
        "name": name,
        "title": kept.text(row.get("title")) or name,
        "sequence": 10 if row.get("sequence") is None else row["sequence"],
        "active": row.get("active") is not False and not gone,
        "company_id": row.get("company_id") or env.company.id,
        "team_id": teams.get(row.get("team_id")),
        "user_id": direct.user(row.get("user_id")),
        "test_type": test,
        "template_id": templates[row["worksheet_template_id"]] if test == "worksheet" else None,
        "test_report_type": row["test_report_type"]
        if row.get("test_report_type") == "zpl"
        else "pdf",
        "worksheet_document_page": 1,
        "measure_on": direct.word("quality_point", row, "measure_on", PER, "operation"),
        **frequency(row),
        "sample_percentage": share if share and 0 < share <= 100 else 100,
        "norm": row.get("norm") or 0,
        "norm_unit": row.get("norm_unit"),
        "tolerance_min": low,
        "tolerance_max": high,
        "must_pass": False,
        "note": direct.words_of(row.get("note")),
        "failure_message": direct.words_of(row.get("failure_message")),
        "reason": kept.text(row.get("reason")) or None,
        **direct.log(row),
    }
    if there is not None:
        values["operation_id"] = step if step in there else None
    return values


def load_points():
    rows, there = kept.rows("quality_point"), None
    if "operation_id" in env[POINT]._fields:  # with Manufacturing
        there = kept.alive("mrp.routing.workcenter", {r.get("operation_id") for r in rows})
    choices = {name: kept.linked("quality.point", name) for name in CHOICES}
    new = direct.insert("pan_quality_point", [point_values(r, choices, there) for r in rows])
    ids = dict(zip((r["id"] for r in rows), new, strict=True))
    keep_worksheets(ids)
    share_templates("pan_quality_point")
    kept.chatter("quality.point", POINT, ids)
    for name, linked in choices.items():
        model = env[POINT]._fields[name].comodel_name
        alive = kept.alive(model, {i for found in linked.values() for i in found})
        pairs = {(ids.get(p), i) for p, found in linked.items() for i in found if i in alive}
        direct.link(POINT, name, {p for p in pairs if p[0]})
    direct.carried("quality_point", ids)


def keep_worksheets(ids):
    """The file of an instruction. The app shows a PDF; another kind is with the files."""
    parked = [("res_model", "=", "oom:quality.point"), ("res_field", "=", "worksheet_document")]
    for file in env["ir.attachment"].search(parked):
        if file.res_id in ids:
            pdf = (file.raw or b"").startswith(b"%PDF-")
            cr.execute(
                "UPDATE ir_attachment SET (res_model, res_id, res_field) = (%s, %s, %s) "
                "WHERE id = %s",
                (POINT, ids[file.res_id], "worksheet_document" if pdf else None, file.id),
            )
    env.invalidate_all()


def share_templates(table):
    """A worksheet template of one company that another one uses is of every company."""
    cr.execute(
        f"UPDATE pan_quality_template t SET company_id = NULL FROM {table} p "
        "WHERE p.template_id = t.id AND p.company_id <> t.company_id"
    )


TEAMS = "quality_alert_team"
if kept.has("quality_point") and direct.once("quality.settings"):
    types = {r["id"]: r.get("technical_name") for r in kept.rows("quality_point_test_type")}
    kept.carried("quality_point_test_type", types)
    templates = direct.map("worksheet.template")
    teams = load_teams()
    load_stages(teams)
    load_reasons()
    direct.tags("quality_tag", "pan.quality.tag")
    load_points()
    direct.count_on("pan.quality.point", "pan_quality_point")
    direct.access(
        "pan_quality",
        {
            "quality.group_quality_manager": "group_manager",
            "quality.group_quality_user": "group_user",
        },
    )
    kept.unplaced("quality_point", KNOWN.split(), "Quality: a control point")
    env.invalidate_all()
    direct.say()
