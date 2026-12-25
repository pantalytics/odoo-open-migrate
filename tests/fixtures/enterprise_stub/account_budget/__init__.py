"""Up to 17.0 a budget is about budgetary positions, from 18.0 about analytic accounts."""

from odoo import fields, models
from odoo.release import version_info

if version_info[0] >= 18:

    class Budget(models.Model):
        _name = "budget.analytic"
        _description = "Budget"
        _inherit = ["mail.thread"]

        name = fields.Char()
        budget_type = fields.Selection([(k, k) for k in ("revenue", "expense", "both")])
        state = fields.Selection([(k, k) for k in ("draft", "confirmed", "revised", "done")])
        date_from = fields.Date()
        date_to = fields.Date()
        company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
        user_id = fields.Many2one("res.users")

    class Line(models.Model):
        _name = "budget.line"
        _description = "Budget Line"

        budget_analytic_id = fields.Many2one("budget.analytic", ondelete="cascade")
        account_id = fields.Many2one("account.analytic.account")
        budget_amount = fields.Float()

else:

    class Post(models.Model):
        _name = "account.budget.post"
        _description = "Budgetary Position"

        name = fields.Char()
        account_ids = fields.Many2many(
            "account.account", "account_budget_rel", "budget_id", "account_id"
        )
        company_id = fields.Many2one("res.company", default=lambda s: s.env.company)

    class OldBudget(models.Model):
        _name = "crossovered.budget"
        _description = "Budget"
        _inherit = ["mail.thread"]

        name = fields.Char()
        user_id = fields.Many2one("res.users")
        date_from = fields.Date()
        date_to = fields.Date()
        state = fields.Selection([(k, k) for k in ("draft", "confirm", "validate", "done")])
        company_id = fields.Many2one("res.company", default=lambda s: s.env.company)

    class OldLine(models.Model):
        _name = "crossovered.budget.lines"
        _description = "Budget Line"

        crossovered_budget_id = fields.Many2one("crossovered.budget", ondelete="cascade")
        general_budget_id = fields.Many2one("account.budget.post")
        analytic_account_id = fields.Many2one("account.analytic.account")
        date_from = fields.Date()
        date_to = fields.Date()
        planned_amount = fields.Float()
