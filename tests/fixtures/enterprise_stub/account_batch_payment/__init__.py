from odoo import fields, models


class Batch(models.Model):
    _name = "account.batch.payment"
    _description = "Batch Payment"
    _inherit = ["mail.thread"]

    name = fields.Char()
    date = fields.Date()
    state = fields.Selection([(k, k) for k in ("draft", "sent", "reconciled")])
    batch_type = fields.Selection([("inbound", "Inbound"), ("outbound", "Outbound")])
    journal_id = fields.Many2one("account.journal")
    payment_ids = fields.One2many("account.payment", "batch_payment_id")
    export_file = fields.Binary()
    export_filename = fields.Char()
    export_file_create_date = fields.Date()


class Payment(models.Model):
    _inherit = "account.payment"

    batch_payment_id = fields.Many2one("account.batch.payment")
