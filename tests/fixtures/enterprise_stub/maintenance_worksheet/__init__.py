from odoo import fields, models


class Request(models.Model):
    _inherit = "maintenance.request"

    worksheet_template_id = fields.Many2one("worksheet.template")
