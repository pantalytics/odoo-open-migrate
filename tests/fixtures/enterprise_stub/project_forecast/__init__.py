from odoo import fields, models


class Slot(models.Model):
    _inherit = "planning.slot"

    project_id = fields.Many2one("project.project")
    task_id = fields.Many2one("project.task")
