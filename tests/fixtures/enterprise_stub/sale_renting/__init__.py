from odoo import fields, models


class Recurrence(models.Model):
    _name = "sale.temporal.recurrence"
    _description = "Rental Period"

    active = fields.Boolean(default=True)
    name = fields.Char(translate=True)
    unit = fields.Selection([(k, k) for k in ("hour", "day", "week", "month", "year")])
    duration = fields.Integer(default=1)
    overnight = fields.Boolean()
    pickup_time = fields.Float()
    return_time = fields.Float()


class Pricing(models.Model):
    _name = "product.pricing"
    _description = "Rental Price"

    currency_id = fields.Many2one("res.currency")
    price = fields.Monetary()
    pricelist_id = fields.Many2one("product.pricelist")
    product_template_id = fields.Many2one("product.template")
    product_variant_ids = fields.Many2many("product.product")
    recurrence_id = fields.Many2one("sale.temporal.recurrence")


class Product(models.Model):
    _inherit = "product.template"

    rent_ok = fields.Boolean()
    extra_daily = fields.Float(company_dependent=True)
    extra_hourly = fields.Float(company_dependent=True)


class Company(models.Model):
    _inherit = "res.company"

    extra_day = fields.Float()
    extra_hour = fields.Float()
    extra_product = fields.Many2one("product.product")
    min_extra_hour = fields.Integer(default=2)


class Order(models.Model):
    _inherit = "sale.order"

    is_rental_order = fields.Boolean()
    rental_start_date = fields.Datetime()
    rental_return_date = fields.Datetime()
    next_action_date = fields.Datetime()
    rental_status = fields.Selection(
        [(k, k) for k in ("draft", "sent", "pickup", "return", "returned", "cancel")]
    )


class Line(models.Model):
    _inherit = "sale.order.line"

    is_rental = fields.Boolean()
    qty_returned = fields.Float()
    reservation_begin = fields.Datetime()
