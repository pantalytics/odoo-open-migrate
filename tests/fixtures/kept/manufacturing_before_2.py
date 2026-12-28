# The rest of manufacturing_before.py, which runs in front of this: the shop floor, PLM, the files.
# -- the shop floor ------------------------------------------------------------------------
many("mrp.workcenter", "employee_ids", "hr.employee", [(bench.id, anna.id), (bench.id, bram.id),
     (bench.id, 99999)])  # fmt: skip
many("mrp.workorder", "employee_assigned_ids", "hr.employee", [
    (saw.id, bram.id), (saw.id, cato.id), (dry.id, cato.id), (dry.id, olaf.id), (dry.id, 99999),
    (done.workorder_ids[0].id, cato.id),
])  # fmt: skip
keep(
    "mrp_workcenter", "id int, employee_costs_hour float", [(bench.id, 40), (oven.id, 0)], "columns"
)
keep(
    "mrp_workcenter_productivity",
    "id int, employee_id int, employee_cost float",
    [
        (times["done0"].id, anna.id, 28), (times["done1"].id, bram.id, 18),
        (times["old"].id, bram.id, 17), (times["open"].id, anna.id, 30),
    ],
    "columns",
)  # fmt: skip
keep(
    "mrp_workorder",
    "id int, employee_costs_hour float",
    [(done.workorder_ids[0].id, 28), (saw.id, 25)],
    "columns",
)
keep("mrp_production", "id int, log_note text", [(running.id, "Mind the <knot>")], "columns")
keep(
    "mrp_routing_workcenter",
    "id int, employee_ratio float",
    [(o.id, n) for t in (table_1, table_2) for o, n in zip(t.operation_ids, (2, 1), strict=True)],
    "columns",
)

# -- engineering changes -------------------------------------------------------------------
keep(
    "mrp_eco_type",
    f"id int, name jsonb, sequence int, color int, alias_id int, {LOG}",
    [(1, {"en_US": "Improve"}, 1, 2, 3, *log), (2, {"en_US": "Repair"}, 2, 0, None, *log)],
)
keep(
    "mrp_eco_stage",
    "id int, name jsonb, sequence int, folded bool, allow_apply_change bool, final_stage bool, "
    f"description jsonb, {LOG}",
    [
        (1, {"en_US": "Idea"}, 1, False, False, False, {"en_US": "Write it down"}, *log),
        (2, {"en_US": "Check"}, 2, False, True, False, None, *log),
        (3, {"en_US": "In use"}, 3, True, False, True, None, *log),
        (4, {"en_US": "Loose"}, 4, False, False, False, None, *log),
        (5, {"en_US": "Nowhere"}, 5, False, False, False, None, *log),
    ],
)
many("mrp.eco.stage", "type_ids", "mrp.eco.type", [(s, 1) for s in (1, 2, 3)] + [(1, 2), (2, 2)])
keep(
    "mrp_eco_approval_template",
    f"id int, name jsonb, sequence int, stage_id int, approval_type text, {LOG}",
    [
        (1, {"en_US": "Engineer"}, 1, 2, "mandatory", *log),
        (2, {"en_US": "Buyer"}, 2, 2, "optional", *log),
        (3, {"en_US": "Gone"}, 3, 2, "comment", *log),
    ],
)
many("mrp.eco.approval.template", "user_ids", "res.users", [(1, bas.id), (2, ann.id), (3, 99999)])
keep("mrp_eco_tag", "id int, name jsonb, color int", [(1, {"en_US": "Cheaper"}, 3)])
keep(
    "mrp_eco",
    "id int, name text, active bool, color int, priority text, type_id int, stage_id int, "
    "user_id int, company_id int, note text, type text, product_tmpl_id int, bom_id int, "
    "new_bom_id int, production_id int, state text, effectivity text, effectivity_date timestamp, "
    f"kanban_state text, email_cc text, {LOG}",
    [
        (1, "ECO0001: First", True, 0, "0", 1, 3, ann.id, main.id, None, "bom",
         table.product_tmpl_id.id, table_0.id, table_1.id, None, "done", "asap", DAY, "normal",
         None, *log),
        (2, "ECO0002: Varnish", True, 5, "1", 1, 2, ann.id, main.id, "<p>Shine</p>", "bom",
         table.product_tmpl_id.id, table_1.id, table_2.id, running.id, "progress", "asap", None,
         "blocked", None, *log),
        (3, "ECO0003: Idea", True, 0, "0", 1, 4, ann.id, main.id, None, "bom",
         chair.product_tmpl_id.id, chair_1.id, None, None, "confirmed", "date", DAY, "normal",
         None, *log),
        (4, "ECO0004: Stool", True, 0, "0", 2, 2, None, main.id, None, "bom",
         stool.product_tmpl_id.id, stool_1.id, stool_2.id, None, "conflict", "asap", None,
         "normal", None, *log),
        (5, "ECO0005: Label", True, 0, "0", 1, 2, ann.id, main.id, "<p>New label</p>", "product",
         lamp.product_tmpl_id.id, None, None, None, "progress", "asap", None, "normal", None, *log),
        (6, "ECO0006: Lost", True, 0, "0", 1, 1, ann.id, main.id, None, "bom", 99999, None, None,
         None, "confirmed", "asap", None, "normal", None, *log),
        (7, "ECO0007: No type", True, 0, "0", None, 4, ann.id, main.id, None, "bom",
         chair.product_tmpl_id.id, chair_1.id, None, None, "confirmed", "asap", None, "normal",
         None, *log),
    ],
)  # fmt: skip
many("mrp.eco", "tag_ids", "mrp.eco.tag", [(2, 1)])
keep(
    "mrp_eco_approval",
    "id int, eco_id int, approval_template_id int, status text, is_closed bool, user_id int, "
    f"approval_date timestamp, {LOG}",
    [
        (1, 1, 1, "approved", True, bas.id, DAY, *log),
        (2, 2, 1, "rejected", True, bas.id, DAY, *log),
        (3, 2, 1, "none", False, None, None, *log),
        (4, 2, 2, "approved", False, ann.id, DAY, *log),
        (5, 5, 1, "approved", False, bas.id, DAY, *log),
        (6, 6, 1, "none", False, None, None, *log),
        (7, 5, 2, "comment", False, ann.id, DAY, *log),
    ],
)
unit, dozen = env.ref("uom.product_uom_unit").id, env.ref("uom.product_uom_dozen").id
keep(
    "mrp_eco_bom_change",
    "id int, eco_id int, rebase_id int, eco_rebase_id int, change_type text, product_id int, "
    "byproduct_id int, old_product_qty float, new_product_qty float, old_uom_id int, new_uom_id int, "
    "old_operation_id int, new_operation_id int",
    [
        (1, 1, None, None, "add", screw.id, None, 0, 8, None, unit),
        (2, 1, None, None, "update", wood.id, None, 3, 4, unit, dozen),
        (3, 2, None, None, "add", varnish.id, None, 0, 1, None, unit),
        (4, 1, None, None, "remove", None, None, 2, 0, unit, None),
    ],
)
keep(
    "mrp_eco_routing_change",
    "id int, eco_id int, change_type text, operation_id int, workcenter_id int, "
    "upd_time_cycle_manual float, upd_time_mode text, upd_time_mode_batch int",
    [
        (1, 1, "add", table_1.operation_ids[1].id, oven.id, 5),
        (2, 1, "update", table_1.operation_ids[0].id, bench.id, -2.5),
    ],
)
keep(
    "mrp_bom",
    "id int, version int, previous_bom_id int",
    [
        (table_0.id, 1, None), (table_1.id, 2, table_0.id), (table_2.id, 3, table_1.id),
        (stool_1.id, 1, None), (stool_2.id, 2, stool_1.id), (chair_1.id, 1, 99999),
    ],
    "columns",
)  # fmt: skip
keep("product_template", "id int, version int", [(lamp.product_tmpl_id.id, 4)], "columns")

# -- worksheets of quality checks ------------------------------------------------------------
keep(
    "worksheet_template",
    f"id int, name jsonb, active bool, company_id int, res_model text, {LOG}",
    [
        (5, {"en_US": "Paint sheet"}, True, main.id, "quality.check", *log),
        (6, {"en_US": "Only a photo"}, True, None, "quality.check", *log),
        (7, {"en_US": "Of a job"}, True, None, "project.task", *log),
    ],
)
cr.execute(
    "UPDATE oom_enterprise.tables SET model = 'worksheet.template' WHERE name = 'worksheet_template'"
)
cr.execute(
    "INSERT INTO oom_enterprise.designs VALUES (5, 'x_sheet_5'), (6, 'x_sheet_6'), (7, 'x_sheet_7')"
)
for i, (sheet, name, ttype, relation, label, options) in enumerate((
    ("x_sheet_5", "x_check_id", "many2one", "quality.check", "Check", None),
    ("x_sheet_5", "x_gloss", "float", None, "Gloss", None),
    ("x_sheet_5", "x_even", "boolean", None, "Even", None),
    ("x_sheet_5", "x_dry", "boolean", None, "Dry", None),
    ("x_sheet_5", "x_color", "selection", None, "Color", [["r", {"en_US": "Red"}]]),
    ("x_sheet_5", "x_photo", "binary", None, "Photo", None),
    ("x_sheet_6", "x_check_id", "many2one", "quality.check", "Check", None),
    ("x_sheet_6", "x_photo", "binary", None, "Photo", None),
    ("x_sheet_7", "x_task_id", "many2one", "project.task", "Task", None),
)):  # fmt: skip
    cr.execute(
        "INSERT INTO oom_enterprise.asked (id, model, name, ttype, relation, label, required, stored, options) "
        "VALUES (%s, %s, %s, %s, %s, %s, false, true, %s)",
        (i, sheet, name, ttype, relation, json.dumps({"en_US": label}),
         options and json.dumps(options)),
    )  # fmt: skip
keep(
    "x_sheet_5",
    f"id int, x_check_id int, x_gloss float, x_even bool, x_dry bool, x_color text, {LOG}",
    [(1, 13, 82.5, True, False, "r", *log), (2, 7777, 1, True, True, None, *log)],
)


# -- design files ----------------------------------------------------------------------------
def design(name, model, record, text):
    return new(
        "product.document", name=name, res_model=model, res_id=record.id, raw=text.encode(),
        attached_on_mrp="bom",
    )  # fmt: skip


plan_file = design("plan.txt", "product.template", table.product_tmpl_id, "one")
paint_file = design("paint.txt", "product.template", table.product_tmpl_id, "blue")
eco_plan = design("plan.txt", "product.template", stool.product_tmpl_id, "two, larger")
eco_new = design("new.txt", "product.template", stool.product_tmpl_id, "new")
env.flush_all()
cr.execute(
    "UPDATE ir_attachment SET res_model = 'oom:mrp.eco', res_id = 2 WHERE id = ANY(%s)",
    ([eco_plan.ir_attachment_id.id, eco_new.ir_attachment_id.id],),
)
keep(
    "product_document", "id int, origin_attachment_id int",
    [(eco_plan.id, plan_file.ir_attachment_id.id), (eco_new.id, None)], "columns",
)  # fmt: skip

# -- who, what they wrote, their files -----------------------------------------------------
rights = [
    (ann.id, "quality.group_quality_user"), (cor.id, "quality.group_quality_user"),
    (bas.id, "quality.group_quality_manager"), (bas.id, "mrp_plm.group_plm_manager"),
    (ann.id, "mrp_plm.group_plm_user"), (cor.id, "mrp_plm.group_plm_user"),
]  # fmt: skip
keep(
    "res_groups_users_rel", "uid int, gid int, group_name text",
    [(u, i, g) for i, (u, g) in enumerate(rights)], "pairs",
)  # fmt: skip
cr.execute("CREATE TABLE oom_enterprise.e_mail_activity AS SELECT * FROM mail_activity WHERE false")
cr.execute("SELECT oom_enterprise.keep('mail_activity', 'rows')")
cr.execute(
    "INSERT INTO oom_enterprise.e_mail_activity (id, res_model, res_id, activity_type_id, user_id, "
    "summary, date_deadline, active) VALUES (900001, 'mrp.eco', 2, 99999, %s, 'Approve', "
    "'2025-03-04', true), (900002, 'quality.alert', 1, %s, %s, 'Call them', '2025-03-04', true)",
    (bas.id, env.ref("mail.mail_activity_data_todo").id, ann.id),
)
PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
for model, rid, field in (
    ("quality.check", 8, "picture"),
    ("quality.check", 9, "worksheet_document"),
    ("quality.point", 4, "worksheet_document"),
    ("mrp.eco", 2, None),
    ("x_sheet_5", 1, "x_photo"),
):
    file = new("ir.attachment", name=field or "drawing.png", raw=PIXEL, mimetype="image/png")
    env.flush_all()
    cr.execute(
        "UPDATE ir_attachment SET res_model = %s, res_field = %s, res_id = %s WHERE id = %s",
        (f"oom:{model}", field, rid, file.id),
    )
for model, rid in (
    ("quality.check", 2),
    ("quality.alert", 1),
    ("mrp.eco", 2),
    ("quality.point", 1),
):
    note = env.user.partner_id.message_post(body=f"About {model}")
    env.flush_all()
    cr.execute(
        "UPDATE mail_message SET model = %s, res_id = %s WHERE id = %s",
        (f"oom:{model}", rid, note.id),
    )
# What the orders and the books said before.
cr.execute(
    "CREATE TABLE oom_enterprise.before AS SELECT w.id, w.duration, w.state FROM mrp_workorder w"
)
cr.execute(
    "CREATE TABLE oom_enterprise.values AS SELECT id, state, quantity, value, price_unit FROM stock_move"
)
cr.commit()
