from odoo import fields, models


class Quote(models.Model):
    _name = "x.ticket.quote"
    _description = "A quote on a ticket"

    name = fields.Char()
    ticket_id = fields.Many2one("helpdesk.ticket")


class Ticket(models.Model):
    _inherit = "helpdesk.ticket"

    x_quote_total = fields.Float()


class Partner(models.Model):
    _inherit = "res.partner"

    support_note = fields.Char()
