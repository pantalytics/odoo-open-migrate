from odoo import fields, models, tools


class Team(models.Model):
    _name = "helpdesk.team"
    _description = "Team"
    _inherit = ["mail.thread"]

    name = fields.Char(required=True, translate=True)
    member_ids = fields.Many2many("res.users")
    stage_ids = fields.Many2many("helpdesk.stage", relation="team_stage_rel")
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    active = fields.Boolean(default=True)


class Stage(models.Model):
    _name = "helpdesk.stage"
    _description = "Stage"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    fold = fields.Boolean()


class Tag(models.Model):
    _name = "helpdesk.tag"
    _description = "Tag"

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()


class Ticket(models.Model):
    _name = "helpdesk.ticket"
    _description = "Ticket"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char(required=True)
    ticket_ref = fields.Char()
    description = fields.Html()
    team_id = fields.Many2one("helpdesk.team")
    stage_id = fields.Many2one("helpdesk.stage", ondelete="restrict", tracking=True)
    tag_ids = fields.Many2many("helpdesk.tag")
    partner_id = fields.Many2one("res.partner")
    partner_email = fields.Char()
    user_id = fields.Many2one("res.users")
    company_id = fields.Many2one("res.company", related="team_id.company_id", store=True)
    priority = fields.Selection([("0", "Low"), ("1", "Medium"), ("2", "High"), ("3", "Urgent")])
    active = fields.Boolean(default=True)
    close_date = fields.Datetime()
    photo = fields.Image()  # an attachment with res_field
    signature = fields.Binary(attachment=False)  # a column of the table itself


class Report(models.Model):
    _name = "helpdesk.ticket.report"
    _description = "Report"
    _auto = False

    team_id = fields.Many2one("helpdesk.team", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            f"CREATE VIEW {self._table} AS (SELECT id, team_id FROM helpdesk_ticket)"
        )


class Partner(models.Model):
    _inherit = "res.partner"

    ticket_ids = fields.One2many("helpdesk.ticket", "partner_id")
    support_level = fields.Selection([("gold", "Gold"), ("basic", "Basic")])
    support_code = fields.Char(company_dependent=True)  # up to 17.0 rows of ir_property
    support_team_id = fields.Many2one("helpdesk.team", company_dependent=True)
    support_badge = fields.Binary()
    support_model_id = fields.Many2one("ir.model", ondelete="cascade")


class Activity(models.Model):
    _inherit = "mail.activity"

    support_note = fields.Char()


class Task(models.Model):
    _inherit = "project.task"

    helpdesk_ticket_id = fields.Many2one("helpdesk.ticket")
    planned_date_begin = fields.Datetime()
    priority = fields.Selection(selection_add=[("9", "On fire")], ondelete={"9": "set default"})


class PaymentMethod(models.Model):
    _inherit = "account.payment.method"

    def _get_payment_method_information(self):
        return super()._get_payment_method_information() | {
            "x_bank_file": {"mode": "multi", "type": ("bank",)}
        }
