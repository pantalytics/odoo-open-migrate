from odoo import fields, models


class Activity(models.Model):
    _inherit = "marketing.activity"

    activity_type = fields.Selection(selection_add=[("sms", "sms")], ondelete={"sms": "cascade"})
