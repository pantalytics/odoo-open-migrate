from odoo import fields, models


def words(*all_):
    return [(k, k) for k in all_]


class Kind(models.Model):
    _name = "quality.point.test_type"
    _description = "Quality Test Type"

    name = fields.Char(translate=True)
    technical_name = fields.Char()
    active = fields.Boolean(default=True)


class Team(models.Model):
    _name = "quality.alert.team"
    _description = "Quality Team"
    _inherit = ["mail.thread"]

    name = fields.Char(translate=True)
    sequence = fields.Integer()
    color = fields.Integer()
    company_id = fields.Many2one("res.company")
    alias_id = fields.Many2one("mail.alias")


class Stage(models.Model):
    _name = "quality.alert.stage"
    _description = "Quality Alert Stage"

    name = fields.Char(translate=True)
    sequence = fields.Integer()
    folded = fields.Boolean()
    done = fields.Boolean()
    team_ids = fields.Many2many("quality.alert.team")


class Reason(models.Model):
    _name = "quality.reason"
    _description = "Root Cause"

    name = fields.Char(translate=True)


class Tag(models.Model):
    _name = "quality.tag"
    _description = "Quality Tag"

    name = fields.Char(translate=True)
    color = fields.Integer()


class Point(models.Model):
    _name = "quality.point"
    _description = "Quality Control Point"
    _inherit = ["mail.thread"]

    name = fields.Char()
    title = fields.Char()
    sequence = fields.Integer()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    team_id = fields.Many2one("quality.alert.team")
    user_id = fields.Many2one("res.users")
    test_type_id = fields.Many2one("quality.point.test_type")
    note = fields.Html(translate=True)
    reason = fields.Html()
    picking_type_ids = fields.Many2many("stock.picking.type")
    product_ids = fields.Many2many("product.product")
    product_category_ids = fields.Many2many("product.category")
    failure_location_ids = fields.Many2many("stock.location")


class Check(models.Model):
    _name = "quality.check"
    _description = "Quality Check"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    title = fields.Char()
    point_id = fields.Many2one("quality.point")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    team_id = fields.Many2one("quality.alert.team")
    test_type_id = fields.Many2one("quality.point.test_type")
    quality_state = fields.Selection(words("none", "pass", "fail"), default="none")
    user_id = fields.Many2one("res.users")
    control_date = fields.Datetime()
    note = fields.Html()
    additional_note = fields.Text()
    picture = fields.Binary(attachment=True)
    picking_id = fields.Many2one("stock.picking")
    product_id = fields.Many2one("product.product")
    failure_location_id = fields.Many2one("stock.location")


class Alert(models.Model):
    _name = "quality.alert"
    _description = "Quality Alert"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    title = fields.Char()
    stage_id = fields.Many2one("quality.alert.stage")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    team_id = fields.Many2one("quality.alert.team")
    user_id = fields.Many2one("res.users")
    reason_id = fields.Many2one("quality.reason")
    tag_ids = fields.Many2many("quality.tag")
    lot_ids = fields.Many2many("stock.lot")
    priority = fields.Selection(words("0", "1", "2", "3"), default="0")
    partner_id = fields.Many2one("res.partner")
    product_id = fields.Many2one("product.product")
    product_tmpl_id = fields.Many2one("product.template")
    picking_id = fields.Many2one("stock.picking")
    check_id = fields.Many2one("quality.check")
    description = fields.Html()
    action_corrective = fields.Html()
    action_preventive = fields.Html()
    date_assign = fields.Datetime()
    date_close = fields.Datetime()
    email_cc = fields.Char()
