"""The names of 19.0: the percentage is on the account."""

from odoo import fields, models


class FiscalCategory(models.Model):
    _name = "account.fiscal.category"
    _description = "Fiscal Category"

    name = fields.Char(translate=True)
    code = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    car_category = fields.Boolean()


class FiscalRate(models.Model):
    _name = "account.account.fiscal.rate"
    _description = "Fiscal Rate"

    related_account_id = fields.Many2one("account.account")
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    date_from = fields.Date()
    rate = fields.Float()


class Account(models.Model):
    _inherit = "account.account"

    fiscal_category_id = fields.Many2one("account.fiscal.category")
