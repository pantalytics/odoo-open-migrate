from odoo import fields, models


class Team(models.Model):
    _inherit = "helpdesk.team"

    use_helpdesk_timesheet = fields.Boolean()
    project_id = fields.Many2one("project.project")


class Line(models.Model):
    _inherit = "account.analytic.line"

    helpdesk_ticket_id = fields.Many2one("helpdesk.ticket")
