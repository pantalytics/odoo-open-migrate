from odoo import fields, models


class Slot(models.Model):
    _inherit = "planning.slot"

    sale_line_id = fields.Many2one("sale.order.line")
    sale_order_id = fields.Many2one(related="sale_line_id.order_id", store=True)
