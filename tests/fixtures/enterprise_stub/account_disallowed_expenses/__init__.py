"""What fiscal categories were up to 18.0: the percentage is on the category. The names are not
verified against a real backup."""

from odoo import fields, models


class Category(models.Model):
    _name = "account.disallowed.expenses.category"
    _description = "Disallowed Expenses Category"

    name = fields.Char(translate=True)
    code = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    car_category = fields.Boolean()


class Rate(models.Model):
    _name = "account.disallowed.expenses.rate"
    _description = "Disallowed Expenses Rate"

    category_id = fields.Many2one("account.disallowed.expenses.category")
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    date_from = fields.Date()
    rate = fields.Float()


class Account(models.Model):
    _inherit = "account.account"

    disallowed_expenses_category_id = fields.Many2one("account.disallowed.expenses.category")
