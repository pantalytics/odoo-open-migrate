from odoo import fields, models


class WorksheetTemplate(models.Model):
    _name = "worksheet.template"
    _description = "Worksheet Template"

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    company_id = fields.Many2one("res.company")
    model_id = fields.Many2one("ir.model", ondelete="cascade")
    action_id = fields.Many2one("ir.actions.act_window")
    report_view_id = fields.Many2one("ir.ui.view")
    res_model = fields.Char()
