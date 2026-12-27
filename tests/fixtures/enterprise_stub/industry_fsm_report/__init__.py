from odoo import fields, models


class Project(models.Model):
    _inherit = "project.project"

    allow_worksheets = fields.Boolean()
    worksheet_template_id = fields.Many2one("worksheet.template")


class Task(models.Model):
    _inherit = "project.task"

    worksheet_template_id = fields.Many2one("worksheet.template")
