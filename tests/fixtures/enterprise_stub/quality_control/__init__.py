from odoo import fields, models


def words(*all_):
    return [(k, k) for k in all_]


ON = words("operation", "product", "move_line")


class Point(models.Model):
    _inherit = "quality.point"

    measure_on = fields.Selection(ON, default="product")
    measure_frequency_type = fields.Selection(words("all", "random", "periodical", "on_demand"))
    measure_frequency_value = fields.Float()
    measure_frequency_unit_value = fields.Integer()
    measure_frequency_unit = fields.Selection(words("day", "week", "month"))
    testing_percentage_within_lot = fields.Float(default=100)
    norm = fields.Float()
    norm_unit = fields.Char(default="mm")
    tolerance_min = fields.Float()
    tolerance_max = fields.Float()
    failure_message = fields.Html(translate=True)


class Check(models.Model):
    _inherit = "quality.check"

    measure = fields.Float()
    measure_on = fields.Selection(ON)
    measure_success = fields.Selection(words("none", "pass", "fail"))
    move_line_id = fields.Many2one("stock.move.line")
    lot_line_id = fields.Many2one("stock.lot")
    qty_tested = fields.Float()
    qty_passed = fields.Float()
    qty_failed = fields.Float()


class Picking(models.Model):
    _inherit = "stock.picking"

    check_ids = fields.One2many("quality.check", "picking_id")
