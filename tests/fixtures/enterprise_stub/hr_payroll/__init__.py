from odoo import fields, models


class Payslip(models.Model):  # an app nothing takes over: its data is in the export only
    _name = "hr.payslip"
    _description = "Pay Slip"
    _inherit = ["mail.thread"]

    name = fields.Char()
    user_id = fields.Many2one("res.users")
    net_wage = fields.Float()
