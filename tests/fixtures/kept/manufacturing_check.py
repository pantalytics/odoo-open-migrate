# What manufacturing_before.py has to look like in Open Manufacturing. Runs after the load
# scripts, twice; the work goes on in manufacturing_settled.py.
from datetime import datetime

env = env(context={**env.context, "active_test": False})
cr = env.cr
DAY = datetime(2025, 3, 3, 8)


def now(model):
    cr.execute("SELECT old, new_model, new FROM oom_enterprise.moved WHERE model = %s", [model])
    return {old: env[there].browse(new) for old, there, new in cr.fetchall()}


def named(model, name, field="name"):
    return env[model].search([(field, "=", name)])


def told(text):
    assert [n for n in said if text in n], f"not in the report: {text}\n" + "\n".join(said)


ann, bas, cor = (named("res.users", n, "login") for n in ("ann", "bas", "cor"))
anna, bram, cato = (named("hr.employee", n) for n in ("Anna", "Bram", "Cato"))
wood, screw, lamp = (named("product.product", n) for n in ("Wood", "Screw", "Lamp"))
done, running, planned, dropped = (
    named("mrp.production", f"MO/{n}") for n in ("DONE", "RUN", "PLAN", "CANCEL")
)
came, coming = named("stock.picking", "IN/DONE"), named("stock.picking", "IN/OPEN")
place = named("stock.location", "Rejects")

# -- nothing of Community's moved ----------------------------------------------------------
cr.execute(
    "SELECT count(*) FROM oom_enterprise.values v JOIN stock_move m USING (id) WHERE "
    "(v.state, v.quantity, v.value, v.price_unit) IS DISTINCT FROM "
    "(m.state, m.quantity, m.value, m.price_unit)"
)
assert cr.fetchone() == (0,)
cr.execute(
    "SELECT count(*) FROM oom_enterprise.before b JOIN mrp_workorder w USING (id) "
    "WHERE (b.duration, b.state) IS DISTINCT FROM (w.duration, w.state)"
)
assert cr.fetchone() == (0,)
assert [p.state for p in (done, planned, dropped)] == ["done", "confirmed", "cancel"]

# -- what Quality is set up with -----------------------------------------------------------
teams, stages = now("quality.alert.team"), now("quality.alert.stage")
assert env["pan.quality.team"].search([]) == teams[1] | teams[2]  # the app's own became one
assert (teams[1].name, teams[1].sequence, teams[1].color) == ("Inspectors", 5, 3)
assert teams[1].alias_name == "quality" and teams[1].alias_contact == "followers"
assert not teams[2].alias_name
assert teams[2].name == "Night" and not teams[2].company_id
assert [s.name for s in env["pan.quality.alert.stage"].search([])] == ["Fresh", "Seen", "Solved"]
assert stages[12].done and stages[12].fold and stages[12].team_ids == teams[1]
cr.execute("SELECT count(*) FROM ir_model_data WHERE model = 'pan.quality.alert.stage'")
assert cr.fetchone() == (4,)  # or the next update makes them again
assert env["pan.quality.reason"].search([]).mapped("name") == ["Wet wood"]
tags = now("quality.tag")
assert tags[1] == tags[2] != tags[3]

points = now("quality.point")
look, length, sawn, dried, odd, backwards, whole, sawn2 = (points[i] for i in range(1, 9))
paint, label_point, photo_only = (points[i] for i in (9, 10, 11))
sheet = paint.template_id
assert paint.test_type == "worksheet" and sheet.name == "Paint sheet"
assert [(q.name, q.answer_type, q.required) for q in sheet.question_ids] == [
    ("Gloss", "measure", False), ("Even", "pass_fail", False), ("Dry", "pass_fail", False),
    ("Color", "text", False),
]  # fmt: skip
assert (label_point.test_type, label_point.test_report_type) == ("print_label", "zpl")
assert photo_only.test_type == "instructions" and not photo_only.template_id
assert env["pan.quality.template"].search([]) == sheet
assert all(not p.must_pass for p in points.values())
assert (look.name, look.title, look.test_type, look.frequency) == (
    "QCP00001", "Look at it", "pass_fail", "all",
)  # fmt: skip
assert look.team_id == teams[1] and look.user_id == ann and look.create_uid == ann
assert look.create_date == DAY and "Look" in look.note and "Set apart" in look.failure_message
cr.execute("SELECT note ->> 'nl_NL' FROM pan_quality_point WHERE id = %s", [look.id])
assert cr.fetchone() == ("<p>Kijk</p>",)
assert look.picking_type_ids == came.picking_type_id and look.product_ids == wood
assert look.failure_location_ids == place and "About quality.point" in look.message_ids[0].body
assert (length.frequency, length.measure_on, length.sample_percentage) == ("on_demand", "line", 25)
assert (length.norm, length.tolerance_min, length.tolerance_max) == (10, 9.5, 10.5)
assert length.norm_unit == "mm" and length.product_ids == lamp and not length.user_id
assert (sawn.frequency, sawn.frequency_count, sawn.frequency_unit) == ("periodical", 2, "week")
assert sawn.operation_id.name == "Saw" and sawn.sample_percentage == 100
assert (dried.title, dried.test_type, dried.frequency) == ("QCP00004", "instructions", "all")
assert not dried.active
files = env["ir.attachment"].search([("res_model", "=", "pan.quality.point")])
assert files.mapped("res_id") == dried.ids and not files.res_field
assert (odd.test_type, odd.measure_on, odd.frequency) == ("instructions", "operation", "all")
assert not odd.active and not odd.operation_id and backwards.product_category_ids
assert env["ir.sequence"].search([("code", "=", "pan.quality.point")]).number_next_actual == 18

# -- checks --------------------------------------------------------------------------------
checks = now("quality.check")
fine, long, short, wood_todo, lamp_todo, screw_todo, by_hand, photo, saw, gone, sawed, lost = (
    checks[i] for i in range(1, 13)
)
assert (fine.state, fine.user_id, fine.control_date, fine.additional_note) == (
    "pass", ann, DAY, "Fine",
)  # fmt: skip
assert fine.point_id == look and fine.picking_id == came and fine.title == "Look at it"
assert (long.state, long.measure, long.has_measure, long.lot_name) == ("fail", 11.25, True, "L1")
assert (long.good_qty, long.failed_qty, long.additional_note) == (1.5, 0.5, False)
assert long.failure_location_id == place and long.norm == 10 and not long.is_blocking
assert "About quality.check" in long.message_ids[0].body
assert short.has_measure and short.measure == 0  # measured, and it was nothing
assert wood_todo.state == "none" and not wood_todo.user_id and not wood_todo.is_manual
assert lamp_todo.move_line_id.lot_id.name == "L3" and lamp_todo.is_manual  # its point: On Demand
assert screw_todo.is_manual and screw_todo.product_id == screw
assert by_hand.title == "By hand" and by_hand.is_manual and not by_hand.failure_location_id
assert "Rejects" in by_hand.additional_note
assert photo.state == "pass" and photo.picture and not photo.product_id
assert saw.workorder_id == running.workorder_ids[0] and saw.production_id == running
assert saw.workcenter_id.name == "Bench" and not saw.product_id and not saw.is_manual
assert (gone.state, gone.additional_note) == ("pass", "Deleted")
assert sawed.employee_id == bram and sawed.product_id
assert lost.state == "none" and not lost.point_id and lost.title == "Lost its point"
files = env["ir.attachment"].search([("res_model", "=", "pan.quality.check")])
painted, to_paint, labelled, felt = (checks[i] for i in range(13, 17))
assert set(files.mapped("res_id")) == {saw.id, painted.id}  # the picture is in its field
assert files.filtered(lambda f: f.res_id == painted.id).name == "Photo"
assert painted.state == "pass" and painted.template_id == sheet
assert [q["name"] for q in painted.questions] == ["Gloss", "Even", "Dry", "Color"]
assert [(a["value"], a["state"]) for a in painted.answers] == [
    (82.5, "none"), ("pass", "pass"), (None, "none"), ("Red", "none"),
]  # fmt: skip
assert "82.5" in painted.answers_table and "Red" in painted.answers_table
assert to_paint.state == "none" and to_paint.questions == sheet.questions and not to_paint.answers
assert labelled.test_type == "print_label" and labelled.label_made
assert "Feel it" in felt.note and "Soft" in felt.reason and felt.is_manual

alerts = now("quality.alert")
assert alerts[1].stage_id == stages[11] and alerts[1].check_id == long and not alerts[1].is_closed
assert (alerts[1].title, alerts[1].priority) == ("Too long", "2") and alerts[1].product_id == lamp
assert alerts[1].tag_ids == tags[1] | tags[3] and alerts[1].lot_ids.name == "L1"
assert (alerts[1].corrective_action, alerts[1].preventive_action) == (
    "<p>Cut</p>", "<p>Measure</p>",
)  # fmt: skip
assert alerts[1].activity_ids.summary == "Call them" and alerts[1].activity_ids.user_id == ann
assert alerts[2].is_closed and alerts[2].date_close == DAY and "Sofa" in alerts[2].description
assert alerts[2].production_id == done and alerts[2].workorder_id == done.workorder_ids[0]
assert alerts[3].product_id == wood and alerts[3].stage_id == stages[10] and alerts[3].title
assert not alerts[2].activity_ids and alerts[2].email_cc == "x@example.com"

# -- rights --------------------------------------------------------------------------------
assert ann.has_group("pan_quality.group_user") and not ann.has_group("pan_quality.group_manager")
assert bas.has_group("pan_quality.group_manager") and bas.has_group("pan_plm.group_manager")
assert not cor.has_group("pan_quality.group_user") and not cor.has_group("stock.group_stock_user")
assert not cor.has_group("pan_plm.group_user") and ann.has_group("pan_plm.group_user")

# -- the shop floor ------------------------------------------------------------------------
bench, oven = named("mrp.workcenter", "Bench"), named("mrp.workcenter", "Oven")
assert bench.pan_employee_ids == anna | bram and not oven.pan_employee_ids
assert running.workorder_ids[0].pan_assigned_employee_ids == bram
assert running.workorder_ids[1].pan_assigned_employee_ids == cato
assert done.workorder_ids[0].pan_assigned_employee_ids == cato  # of what is closed: as it was
times = running.workorder_ids[0].time_ids.sorted("date_start")
assert times.mapped("pan_employee_id.name") == ["Bram", "Anna"]
assert times[0].date_end and not times[1].date_end  # clocked in, still
assert done.workorder_ids.time_ids.mapped("pan_employee_id") == anna | bram
assert done.company_id.pan_shop_floor_sign_in
assert not named("res.company", "Other").pan_shop_floor_sign_in
assert running.message_ids.filtered(lambda m: "Mind the &lt;knot&gt;" in m.body)
assert (bench.pan_cost_per_employee, oven.pan_cost_per_employee) == (40, 0)
assert running.workorder_ids.operation_id.mapped("pan_employee_ratio") == [2, 1]
assert done.workorder_ids.mapped("pan_planned_costs_hour") == [80, 0]
assert bench.pan_employee_cost and oven.pan_employee_cost  # somebody was counted there
assert sorted(done.workorder_ids.time_ids.mapped("pan_hourly_cost")) == [18, 28]
assert done.workorder_ids[0].pan_employee_costs_hour == 28
assert not running.workorder_ids.time_ids.filtered("pan_hourly_cost")

# -- engineering changes -------------------------------------------------------------------
kinds, plm = now("mrp.eco.type"), now("mrp.eco.stage")
assert env["pan.plm.type"].search([]) == kinds[1] | kinds[2]
assert kinds[1].alias_name == "eco" and not kinds[2].alias_name
defaults = str({"type_id": kinds[1].id})
assert kinds[1].alias_id.alias_defaults == defaults, kinds[1].alias_id.alias_defaults
assert kinds[1].alias_id.alias_model_id.model == "pan.plm.change"
assert env["mail.alias"].search_count([("alias_model_id.model", "=", "pan.plm.change")]) == 2
assert env["pan.plm.stage"].search([]).mapped("name") == ["Idea", "Check", "In use", "Loose"]
assert plm[2].allow_apply and plm[3].is_final and plm[3].fold and plm[1].description
assert plm[1].type_ids == kinds[1] | kinds[2] and plm[3].type_ids == kinds[1]
roles = now("mrp.eco.approval.template")
assert [r.is_required for r in roles.values()] == [True, False, False]
assert roles[1].user_ids == bas and not roles[3].user_ids

changes = now("mrp.eco")
assert sorted(changes) == [1, 2, 3, 4, 5]
first, varnish, idea, stool, label = changes.values()
assert (first.state, first.done_date, first.version) == ("done", DAY, 2)
assert first.bom_id.pan_version == 1 and first.new_bom_id.active and not first.bom_id.active
assert first.approval_ids.mapped("state") == ["approved"] and first.approval_ids.user_id == bas
rows = [(r.kind, r.action, r.name, r.field_name, r.old_value, r.new_value) for r in first.line_ids]
assert rows == [
    ("component", "add", "Screw", False, False, "8 Units"),
    ("component", "update", "Wood", "product_qty", "3 Units", "4 Dozens"),
    ("component", "update", "Wood", "product_uom_id", "Units", "Dozens"),
    ("component", "remove", False, False, "2 Units", False),
    ("operation", "add", "Dry", False, False, "Oven"),
    ("operation", "update", "Saw", "time_cycle_manual", False, "-2.5"),
], rows
assert varnish.state == "progress" and varnish.version == 3 and varnish.priority == "1"
assert varnish.new_bom_id.pan_change_id == varnish and not varnish.new_bom_id.active
assert varnish.new_bom_id.pan_previous_bom_id == varnish.bom_id == first.new_bom_id
rows = {
    (r.kind, r.action, r.name, r.field_name, r.old_value, r.new_value)
    for r in varnish.line_ids.filtered(lambda r: r.kind != "document")
}
assert rows == {
    ("operation", "update", "Dry", "time_cycle_manual", "5", "9"),
    ("component", "update", "Screw", "product_qty", "8", "7"),
    ("component", "add", "Varnish", False, "", "1 Units"),
    ("step", "update", "Saw straight", "frequency", "periodical", "all"),
}, rows
files = {d.name: d for d in varnish.document_ids}
assert sorted(files) == ["new.txt", "paint.txt", "plan.txt"]
first_plan = named("product.document", "plan.txt") - files["plan.txt"]
assert files["plan.txt"].pan_origin_ref == first_plan.id and files["plan.txt"].pan_of_product
assert not files["new.txt"].pan_origin_ref and not files["new.txt"].pan_of_product
assert files["plan.txt"].raw == b"two, larger" and first_plan.raw == b"one"
rows = {(r.action, r.name, r.field_name) for r in varnish.line_ids if r.kind == "document"}
assert rows == {("update", "plan.txt", "checksum"), ("add", "new.txt", False)}, rows
assert not varnish.has_conflict and varnish.production_id == running
assert varnish.tag_ids.name == "Cheaper" and varnish.note == "<p>Shine</p>"
said_of = {a.role_id: a.state for a in varnish.approval_ids}
assert said_of == {roles[1]: "open", roles[2]: "approved", roles[3]: "open"}, said_of
asked = varnish.activity_ids
assert asked.user_id == bas and asked.activity_type_id == env.ref("pan_plm.activity_approve")
assert asked.summary == "Approve" and len(asked) == 1  # the one that was there
bodies = "".join(varnish.message_ids.mapped("body"))
assert "About mrp.eco" in bodies and "Blocked" in bodies
on_changes = env["ir.attachment"].search([("res_model", "=", "pan.plm.change")])
assert set(on_changes.mapped("res_id")) == {varnish.id} and len(on_changes) == 4
assert (idea.state, idea.effectivity, idea.new_bom_id.id) == ("draft", "date", False)
assert idea.stage_id == plm[4] and plm[4].type_ids == kinds[1]  # else it is for every type
assert stool.state == "progress" and stool.line_ids.mapped("new_value") == ["2"]
assert (label.apply_on, label.version, label.state) == ("product", 5, "progress")
assert lamp.product_tmpl_id.pan_version == 4
assert {a.role_id: a.state for a in label.approval_ids}[roles[1]] == "approved"
assert not env["mail.mail"].search([("model", "in", ("pan.plm.change", "pan.quality.alert"))])

# -- the report, and what is in the export only --------------------------------------------
for text in (
    "1 worksheet templates are here", "1 worksheet templates ask nothing", "1 boxes on worksheets",
    "1 filled in worksheets are on", "1 filled in worksheets are of", "1 pictures and files",
    "1 design files had no copy", "4 stages of quality alerts that came with",
    "1 quality tags had the name", "2 control points registered a component",
    "1 control points were asked at random in 0 percent", "3 control points tested 0 percent",
    "1 control points had no period", "1 control points measure with a minimum above",
    "1 control points were a step of an operation", "1 people who used Quality", "1 people who used PLM", "1 checks were a step",
    "1 checks had a result we do not know", "1 checks had a control point", "1 failed checks sent",
    "1 open checks are not asked", "2 open checks named somebody", "field component_id",
    "1 quality alerts had no stage", "1 quality alerts named a product",
    "1 people were clocked in", "2 people were assigned", "1 operators have no PIN",
    "1 manufacturing orders had a note",
    "1 work centers had a cost per hour", "1 times on orders that are still open",
    "1 approval roles have nobody left",
    "1 engineering changes had no type", "1 engineering changes had no product",
    "1 open engineering changes were started before", "1 open engineering changes have an effective",
    "1 open engineering changes were blocked", "1 answers to an approval", "1 approvals have no role",
    "1 lines of applied", "1 stages had no type",
):  # fmt: skip
    told(text)
cr.execute("SELECT name, id FROM oom_enterprise.carried ORDER BY 1, 2")
carried = {}
for table, i in cr.fetchall():
    carried.setdefault(table, []).append(i)
assert carried["quality_point"] == [1, 2, 3, 4, 6, 7, 8, 9, 10, 11]  # 5 has words we do not know
assert carried["quality_check"] == [*range(1, 12), *range(13, 17)]
assert carried["mrp_eco"] == [1, 2, 3, 4, 5] and carried["mrp_eco_approval"] == [1, 2, 3, 4, 5, 7]
assert carried["product_template"] == lamp.product_tmpl_id.ids and len(carried["mrp_bom"]) == 6
