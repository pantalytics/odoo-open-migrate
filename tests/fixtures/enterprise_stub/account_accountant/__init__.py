from odoo import fields, models


class FiscalYear(models.Model):
    _name = "account.fiscal.year"
    _description = "Fiscal Year"

    name = fields.Char()
    date_from = fields.Date()
    date_to = fields.Date()
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
