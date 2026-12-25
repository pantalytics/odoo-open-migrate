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
    description = fields.Html(translate=True)
    sequence = fields.Integer(default=10)
    color = fields.Integer()
    auto_assignment = fields.Boolean()
    assign_method = fields.Selection([(k, k) for k in ("randomly", "balanced", "tags")])
    privacy_visibility = fields.Selection(
        [(k, k) for k in ("invited_internal", "internal", "portal")], default="portal"
    )
    use_alias = fields.Boolean()
    alias_id = fields.Many2one("mail.alias", ondelete="restrict")
    use_sla = fields.Boolean()
    use_rating = fields.Boolean()
    use_website_helpdesk_form = fields.Boolean()
    allow_portal_ticket_closing = fields.Boolean()
    auto_close_ticket = fields.Boolean()
    auto_close_day = fields.Integer()
    to_stage_id = fields.Many2one("helpdesk.stage")
    from_stage_ids = fields.Many2many("helpdesk.stage", relation="team_stage_auto_close_from_rel")
    resource_calendar_id = fields.Many2one("resource.calendar")
    ticket_properties = fields.PropertiesDefinition()


class Stage(models.Model):
    _name = "helpdesk.stage"
    _description = "Stage"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    fold = fields.Boolean()
    active = fields.Boolean(default=True)
    description = fields.Text(translate=True)
    template_id = fields.Many2one("mail.template")


class TicketType(models.Model):
    _name = "helpdesk.ticket.type"
    _description = "Ticket Type"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)


class Sla(models.Model):
    _name = "helpdesk.sla"
    _description = "SLA Policy"

    name = fields.Char(required=True)
    description = fields.Html()
    active = fields.Boolean(default=True)
    team_id = fields.Many2one("helpdesk.team")
    stage_id = fields.Many2one("helpdesk.stage")
    exclude_stage_ids = fields.Many2many("helpdesk.stage")
    tag_ids = fields.Many2many("helpdesk.tag")
    partner_ids = fields.Many2many("res.partner")
    priority = fields.Selection([(k, k) for k in "0123"])
    company_id = fields.Many2one("res.company", related="team_id.company_id", store=True)
    time = fields.Float()


class SlaStatus(models.Model):
    _name = "helpdesk.sla.status"
    _description = "SLA Status"

    ticket_id = fields.Many2one("helpdesk.ticket", ondelete="cascade")
    sla_id = fields.Many2one("helpdesk.sla", ondelete="cascade")
    sla_stage_id = fields.Many2one("helpdesk.stage")
    deadline = fields.Datetime()
    reached_datetime = fields.Datetime()
    exceeded_hours = fields.Float()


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
    ticket_type_id = fields.Many2one("helpdesk.ticket.type")
    partner_name = fields.Char()
    partner_phone = fields.Char()
    kanban_state = fields.Selection([(k, k) for k in ("normal", "done", "blocked")])
    color = fields.Integer()
    access_token = fields.Char()
    email_cc = fields.Char()
    assign_date = fields.Datetime()
    date_last_stage_update = fields.Datetime()
    close_hours = fields.Integer()
    properties = fields.Properties(definition="team_id.ticket_properties")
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
