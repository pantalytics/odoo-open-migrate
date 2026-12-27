from odoo import fields, models


def words(*all_):
    return [(k, k) for k in all_]


ACT = words("add", "remove", "update")


class Bom(models.Model):
    _inherit = "mrp.bom"

    version = fields.Integer(default=1)
    previous_bom_id = fields.Many2one("mrp.bom")


class Template(models.Model):
    _inherit = "product.template"

    version = fields.Integer(default=1)


class Type(models.Model):
    _name = "mrp.eco.type"
    _description = "ECO Type"
    _inherit = ["mail.thread"]

    name = fields.Char(translate=True)
    sequence = fields.Integer()
    color = fields.Integer()
    alias_id = fields.Many2one("mail.alias")
    stage_ids = fields.Many2many("mrp.eco.stage")


class Stage(models.Model):
    _name = "mrp.eco.stage"
    _description = "ECO Stage"

    name = fields.Char(translate=True)
    sequence = fields.Integer()
    folded = fields.Boolean()
    allow_apply_change = fields.Boolean()
    final_stage = fields.Boolean()
    description = fields.Text(translate=True)
    type_ids = fields.Many2many("mrp.eco.type")
    approval_template_ids = fields.One2many("mrp.eco.approval.template", "stage_id")


class Role(models.Model):
    _name = "mrp.eco.approval.template"
    _description = "ECO Approval Template"

    name = fields.Char()
    sequence = fields.Integer()
    stage_id = fields.Many2one("mrp.eco.stage")
    approval_type = fields.Selection(words("optional", "mandatory", "comment"))
    user_ids = fields.Many2many("res.users")


class Tag(models.Model):
    _name = "mrp.eco.tag"
    _description = "ECO Tag"

    name = fields.Char()
    color = fields.Integer()


class Change(models.Model):
    _name = "mrp.eco"
    _description = "Engineering Change Order"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    active = fields.Boolean(default=True)
    color = fields.Integer()
    priority = fields.Selection(words("0", "1"), default="0")
    type_id = fields.Many2one("mrp.eco.type")
    stage_id = fields.Many2one("mrp.eco.stage")
    tag_ids = fields.Many2many("mrp.eco.tag")
    user_id = fields.Many2one("res.users")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    note = fields.Html()
    type = fields.Selection(words("product", "bom"), default="bom")
    product_tmpl_id = fields.Many2one("product.template")
    bom_id = fields.Many2one("mrp.bom")
    new_bom_id = fields.Many2one("mrp.bom")
    production_id = fields.Many2one("mrp.production")
    state = fields.Selection(words("confirmed", "progress", "rebase", "conflict", "done"))
    effectivity = fields.Selection(words("asap", "date"), default="asap")
    effectivity_date = fields.Datetime()
    kanban_state = fields.Selection(words("normal", "done", "blocked"), default="normal")
    email_cc = fields.Char()


class Approval(models.Model):
    _name = "mrp.eco.approval"
    _description = "ECO Approval"

    eco_id = fields.Many2one("mrp.eco", ondelete="cascade")
    approval_template_id = fields.Many2one("mrp.eco.approval.template")
    status = fields.Selection(words("none", "comment", "approved", "rejected"))
    is_closed = fields.Boolean()
    user_id = fields.Many2one("res.users")
    approval_date = fields.Datetime()


class BomChange(models.Model):
    _name = "mrp.eco.bom.change"
    _description = "ECO BoM Change"

    eco_id = fields.Many2one("mrp.eco", ondelete="cascade")
    rebase_id = fields.Many2one("mrp.eco")
    eco_rebase_id = fields.Many2one("mrp.eco")
    change_type = fields.Selection(ACT)
    bom_line_id = fields.Many2one("mrp.bom.line")
    byproduct_id = fields.Many2one("mrp.bom.byproduct")
    product_id = fields.Many2one("product.product")
    old_product_qty = fields.Float()
    new_product_qty = fields.Float()
    old_uom_id = fields.Many2one("uom.uom")
    new_uom_id = fields.Many2one("uom.uom")
    old_operation_id = fields.Many2one("mrp.routing.workcenter")
    new_operation_id = fields.Many2one("mrp.routing.workcenter")


class RoutingChange(models.Model):
    _name = "mrp.eco.routing.change"
    _description = "ECO Routing Change"

    eco_id = fields.Many2one("mrp.eco", ondelete="cascade")
    change_type = fields.Selection(ACT)
    operation_id = fields.Many2one("mrp.routing.workcenter")
    workcenter_id = fields.Many2one("mrp.workcenter")
    upd_time_cycle_manual = fields.Float()
    upd_time_mode = fields.Char()
    upd_time_mode_batch = fields.Integer()
