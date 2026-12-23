from odoo import fields, models


class Ticket(models.Model):
    _inherit = "helpdesk.ticket"

    sale_order_id = fields.Many2one("sale.order")
