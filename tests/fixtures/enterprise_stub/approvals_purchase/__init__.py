from odoo import fields, models


class Category(models.Model):
    _inherit = "approval.category"

    approval_type = fields.Selection([("purchase", "Create RFQs")])


class ProductLine(models.Model):
    _inherit = "approval.product.line"

    seller_id = fields.Many2one("product.supplierinfo")
    purchase_order_line_id = fields.Many2one("purchase.order.line")
