from odoo import fields

partner = env["res.partner"].create(
    {"name": "Test Customer BV", "support_level": "gold", "support_code": "S-1"}
)
team = env.ref("helpdesk.team_1")
partner.write(
    {"support_team_id": team.id, "support_model_id": env["ir.model"]._get_id("res.partner")}
)
partner.activity_schedule("mail.mail_activity_data_todo", summary="Visit").support_note = "gate B"
new, done = env.ref("helpdesk.stage_new"), env.ref("helpdesk.stage_done")
tag = env["helpdesk.tag"].create({"name": "Printer"})
tickets = env["helpdesk.ticket"].create(
    [
        {
            "name": f"Ticket {i}",
            "ticket_ref": f"{i:05}",
            "team_id": team.id,
            "stage_id": (done if i % 3 == 0 else new).id,
            "partner_id": partner.id,
            "tag_ids": [(6, 0, tag.ids)],
            "user_id": env.user.id,
            "priority": str(i % 4),
            "description": "<p>Help</p>",
        }
        for i in range(1, 13)
    ]
)
tickets[0].message_post(body="First answer", message_type="comment")
tickets[0].activity_schedule("mail.mail_activity_data_todo", summary="Call back")
env["ir.attachment"].create(
    {"name": "photo.txt", "raw": b"photo", "res_model": "helpdesk.ticket", "res_id": tickets[0].id}
)
project = env["project.project"].create({"name": "Support work"})
env["project.task"].create(
    {
        "name": "Fix it",
        "project_id": project.id,
        "helpdesk_ticket_id": tickets[0].id,
        "planned_date_begin": fields.Datetime.now(),
        "priority": "9",
    }
)
bank = env["account.journal"].search([("type", "=", "bank")], limit=1)
by_file = bank.outbound_payment_method_line_ids.filtered(lambda m: m.code == "x_bank_file")
if not by_file:
    by_file = env["account.payment.method.line"].create(
        {"journal_id": bank.id, "payment_method_id": env.ref("helpdesk.method_bank_file").id}
    )
paid, draft = env["account.payment"].create(
    [
        {
            "payment_type": "outbound",
            "partner_type": "supplier",
            "partner_id": partner.id,
            "amount": amount,
            "journal_id": bank.id,
            "payment_method_line_id": by_file.id,
        }
        for amount in (10, 20)
    ]
)
paid.action_post()
if "property_outbound_payment_method_line_id" in partner:
    partner.property_outbound_payment_method_line_id = by_file
M = env["ir.model"]
F = env["ir.model.fields"]
pm = M._get("res.partner")
F.create(
    {"name": "x_studio_region", "model_id": pm.id, "ttype": "char", "field_description": "Region"}
)
F.create(
    {
        "name": "x_studio_ticket",
        "model_id": pm.id,
        "ttype": "many2one",
        "relation": "helpdesk.ticket",
        "field_description": "Main ticket",
    }
)
F.create(
    {
        "name": "x_studio_ticket_name",
        "model_id": pm.id,
        "ttype": "char",
        "related": "x_studio_ticket.name",
        "field_description": "Main ticket name",
    }
)
F.create(
    {
        "name": "x_studio_floor",
        "model_id": M._get("helpdesk.ticket").id,
        "ttype": "char",
        "field_description": "Floor",
    }
)
xm = M.create({"name": "Machines", "model": "x_machine", "state": "manual"})
env["x_machine"].create({"x_name": "Press 1"})
partner.write({"x_studio_region": "North", "x_studio_ticket": tickets[2].id})
tickets[1]["x_studio_floor"] = "3"
env["ir.ui.view"].create(
    {
        "name": "Studio: partner",
        "model": "res.partner",
        "inherit_id": env.ref("base.view_partner_form").id,
        "arch": "<data><field name='email' position='after'><field name='x_studio_region'/></field><field name='phone' position='after'><field name='x_studio_ticket'/></field></data>",
    }
)
env["ir.ui.view"].create(
    {
        "name": "Studio: ticket",
        "model": "helpdesk.ticket",
        "inherit_id": env.ref("helpdesk.ticket_form").id,
        "arch": "<data><field name='name' position='after'><field name='x_studio_floor'/></field></data>",
    }
)
env["ir.actions.act_window"].create(
    {"name": "My tasks", "res_model": "project.task", "view_mode": "gantt,list,form"}
)
env["ir.module.module"].create(
    {
        "name": "studio_customization",
        "state": "installed",
        "author": "Odoo",
        "license": "LGPL-3",
        "latest_version": "19.0.1.0",
    }
)
env["ir.config_parameter"].set_param("database.enterprise_code", "TEST000")
env["x.ticket.quote"].create({"name": "Quote 1", "ticket_id": tickets[0].id})
partner["support_note"] = "of the customer's own app"
env.cr.commit()
print("CUSTOMER ok")
