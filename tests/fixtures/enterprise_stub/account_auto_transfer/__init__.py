from odoo import fields, models


class TransferModel(models.Model):
    _name = "account.transfer.model"
    _description = "Automatic Transfer"

    name = fields.Char()
    active = fields.Boolean(default=True)
    journal_id = fields.Many2one("account.journal")
    company_id = fields.Many2one(related="journal_id.company_id")
    frequency = fields.Selection([(k, k) for k in ("month", "quarter", "year")])
    state = fields.Selection([(k, k) for k in ("disabled", "in_progress")])
    date_start = fields.Date()
    date_stop = fields.Date()
    account_ids = fields.Many2many("account.account", "account_model_rel")
    line_ids = fields.One2many("account.transfer.model.line", "transfer_model_id")


class TransferModelLine(models.Model):
    _name = "account.transfer.model.line"
    _description = "Automatic Transfer Line"

    transfer_model_id = fields.Many2one("account.transfer.model")
    account_id = fields.Many2one("account.account")
    sequence = fields.Integer()
    percent = fields.Float()
    analytic_account_ids = fields.Many2many("account.analytic.account")
    partner_ids = fields.Many2many("res.partner")


class Move(models.Model):
    _inherit = "account.move"

    transfer_model_id = fields.Many2one("account.transfer.model")
