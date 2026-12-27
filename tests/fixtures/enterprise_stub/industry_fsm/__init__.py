from odoo import api, fields, models


class Project(models.Model):
    _inherit = "project.project"

    is_fsm = fields.Boolean()


class Task(models.Model):
    _inherit = "project.task"

    is_fsm = fields.Boolean(related="project_id.is_fsm")
    planned_date_begin = fields.Datetime()
    fsm_done = fields.Boolean()
    worksheet_signature = fields.Binary()
    worksheet_signed_by = fields.Char()
    partner_zip = fields.Char()

    @api.model
    def _fsm_projects(self):
        return self.env["project.project"].search([("is_fsm", "=", True)])
