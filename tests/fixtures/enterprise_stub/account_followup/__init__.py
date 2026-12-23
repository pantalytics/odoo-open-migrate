from odoo import fields, models


class Level(models.Model):
    _name = "account_followup.followup.line"
    _description = "Follow-up Level"

    name = fields.Char(required=True, translate=True)
    delay = fields.Integer()
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    send_email = fields.Boolean(default=True)
    send_letter = fields.Boolean()
    send_sms = fields.Boolean()
    create_activity = fields.Boolean()


class Line(models.Model):
    _inherit = "account.move.line"

    followup_line_id = fields.Many2one("account_followup.followup.line")


class Partner(models.Model):
    _inherit = "res.partner"

    followup_next_action_date = fields.Date(company_dependent=True)
    followup_responsible_id = fields.Many2one("res.users", company_dependent=True)
    followup_reminder_type = fields.Selection(
        [("automatic", "Automatic"), ("manual", "Manual")], company_dependent=True
    )
