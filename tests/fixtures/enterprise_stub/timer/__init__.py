from odoo import fields, models


class Timer(models.Model):
    _name = "timer.timer"
    _description = "Timer"

    timer_start = fields.Datetime()
    timer_pause = fields.Datetime()
    res_model = fields.Char()
    res_id = fields.Integer()
    user_id = fields.Many2one("res.users")
