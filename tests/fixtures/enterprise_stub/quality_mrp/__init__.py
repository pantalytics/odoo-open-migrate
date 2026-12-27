from odoo import fields, models


class Check(models.Model):
    _inherit = "quality.check"

    production_id = fields.Many2one("mrp.production")


class Alert(models.Model):
    _inherit = "quality.alert"

    production_id = fields.Many2one("mrp.production")
