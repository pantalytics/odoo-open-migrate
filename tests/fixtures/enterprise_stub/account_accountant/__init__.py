from odoo import fields, models


class FiscalYear(models.Model):
    _name = "account.fiscal.year"
    _description = "Fiscal Year"

    name = fields.Char()
    date_from = fields.Date()
    date_to = fields.Date()
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)


class Company(models.Model):
    _inherit = "res.company"

    deferred_expense_journal_id = fields.Many2one("account.journal")
    deferred_revenue_journal_id = fields.Many2one("account.journal")
    deferred_expense_account_id = fields.Many2one("account.account")
    deferred_revenue_account_id = fields.Many2one("account.account")
    generate_deferred_expense_entries_method = fields.Selection(
        [("on_validation", "On validation"), ("manual", "Manually")], default="on_validation"
    )
    generate_deferred_revenue_entries_method = fields.Selection(
        [("on_validation", "On validation"), ("manual", "Manually")], default="on_validation"
    )
    deferred_expense_amount_computation_method = fields.Selection(
        [(k, k) for k in ("day", "month", "full_months")], default="month"
    )
    deferred_revenue_amount_computation_method = fields.Selection(
        [(k, k) for k in ("day", "month", "full_months")], default="month"
    )


class Move(models.Model):
    _inherit = "account.move"

    deferred_move_ids = fields.Many2many(
        "account.move", "account_move_deferred_rel", "original_move_id", "deferred_move_id"
    )


class MoveLine(models.Model):
    _inherit = "account.move.line"

    deferred_start_date = fields.Date()
    deferred_end_date = fields.Date()
