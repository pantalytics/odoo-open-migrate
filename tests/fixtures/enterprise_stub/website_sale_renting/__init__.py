from odoo import fields, models

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Company(models.Model):
    _inherit = "res.company"

    renting_minimal_time_duration = fields.Integer()
    renting_minimal_time_unit = fields.Selection(
        [(k, k) for k in ("hour", "day", "week", "month")], default="hour"
    )
    for day in DAYS:
        locals()[f"renting_forbidden_{day}"] = fields.Boolean()
    del day


class Website(models.Model):
    _inherit = "website"

    tz = fields.Selection([(k, k) for k in ("UTC", "Europe/Brussels", "Asia/Tokyo")])
