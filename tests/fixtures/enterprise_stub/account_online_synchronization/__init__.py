from odoo import fields, models


class OnlineLink(models.Model):
    _name = "account.online.link"
    _description = "Bank Connection"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    state = fields.Selection([(k, k) for k in ("connected", "error", "disconnected")])
    client_id = fields.Char(tracking=True)
    refresh_token = fields.Char()
    access_token = fields.Char()
    provider_data = fields.Char()
    provider_type = fields.Char()
    auto_sync = fields.Boolean(default=True)
    last_refresh = fields.Datetime()
    expiring_synchronization_date = fields.Date()


class OnlineAccount(models.Model):
    _name = "account.online.account"
    _description = "Bank Account of a Connection"

    account_online_link_id = fields.Many2one("account.online.link")
    name = fields.Char()
    online_identifier = fields.Char()
    account_data = fields.Char()
    account_number = fields.Char()
    currency_id = fields.Many2one("res.currency")
    balance = fields.Float()
    last_sync = fields.Date()


class Journal(models.Model):
    _inherit = "account.journal"

    account_online_account_id = fields.Many2one("account.online.account")
    account_online_link_id = fields.Many2one("account.online.link")
