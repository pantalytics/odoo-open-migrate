from odoo import api, fields, models


class Timer(models.Model):
    _name = "timer.timer"
    _description = "Timer"

    timer_start = fields.Datetime()
    timer_pause = fields.Datetime()
    res_model = fields.Char()
    res_id = fields.Integer()
    user_id = fields.Many2one("res.users")


class WorksheetTemplate(models.Model):
    _name = "worksheet.template"
    _description = "Worksheet Template"

    name = fields.Char(required=True)
    model_id = fields.Many2one("ir.model", ondelete="cascade")


class Project(models.Model):
    _inherit = "project.project"

    is_fsm = fields.Boolean()


class Task(models.Model):
    _inherit = "project.task"

    is_fsm = fields.Boolean(related="project_id.is_fsm")
    planned_date_begin = fields.Datetime()
    fsm_done = fields.Boolean()
    worksheet_template_id = fields.Many2one("worksheet.template")
    worksheet_signature = fields.Binary()
    worksheet_signed_by = fields.Char()
    partner_zip = fields.Char()

    @api.model
    def _fsm_projects(self):
        return self.env["project.project"].search([("is_fsm", "=", True)])
