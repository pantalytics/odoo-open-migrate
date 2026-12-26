from odoo import fields, models


class Product(models.Model):
    _inherit = "product.template"

    preparation_time = fields.Float(company_dependent=True)


class Company(models.Model):
    _inherit = "res.company"

    padding_time = fields.Float()
    rental_loc_id = fields.Many2one("stock.location")


class Line(models.Model):
    _inherit = "sale.order.line"

    reserved_lot_ids = fields.Many2many("stock.lot", "rental_reserved_lot_rel")
    pickedup_lot_ids = fields.Many2many("stock.lot", "rental_pickedup_lot_rel")
    returned_lot_ids = fields.Many2many("stock.lot", "rental_returned_lot_rel")

    def _action_launch_stock_rule(self, *args, **kwargs):
        """What is rented out makes no delivery by itself: the test makes its moves."""
        return super(Line, self.filtered(lambda x: not x.is_rental))._action_launch_stock_rule(
            *args, **kwargs
        )
