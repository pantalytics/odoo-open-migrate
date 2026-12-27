from odoo import fields, models


class Loan(models.Model):
    _name = "account.loan"
    _description = "Loan"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    state = fields.Selection([(k, k) for k in ("draft", "running", "closed", "cancelled")])
    date = fields.Date()
    skip_until_date = fields.Date()
    duration = fields.Integer()
    amount_borrowed = fields.Float()
    interest = fields.Float()
    long_term_account_id = fields.Many2one("account.account")
    short_term_account_id = fields.Many2one("account.account")
    expense_account_id = fields.Many2one("account.account")
    journal_id = fields.Many2one("account.journal")
    asset_group_id = fields.Many2one("account.asset.group")
    loan_properties = fields.Properties(definition="journal_id.loan_properties_definition")
    line_ids = fields.One2many("account.loan.line", "loan_id")


class LoanLine(models.Model):
    _name = "account.loan.line"
    _description = "Loan Line"

    loan_id = fields.Many2one("account.loan", ondelete="cascade")
    date = fields.Date()
    principal = fields.Float()
    interest = fields.Float()
    payment = fields.Float()
    long_term_theoretical_balance = fields.Float()
    short_term_theoretical_balance = fields.Float()


class Journal(models.Model):
    _inherit = "account.journal"

    loan_properties_definition = fields.PropertiesDefinition()


class Move(models.Model):
    _inherit = "account.move"

    generating_loan_line_id = fields.Many2one("account.loan.line")
    is_loan_payment_move = fields.Boolean()
