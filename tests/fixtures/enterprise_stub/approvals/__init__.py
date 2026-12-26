from odoo import fields, models

USE = [(k, k) for k in ("required", "optional", "no")]
SAID = [(k, k) for k in ("new", "pending", "waiting", "approved", "refused", "cancel")]


class Category(models.Model):
    _name = "approval.category"
    _description = "Approval Category"

    name = fields.Char(translate=True)
    description = fields.Char(translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer()
    company_id = fields.Many2one("res.company")
    approval_minimum = fields.Integer(default=1)
    approver_sequence = fields.Boolean()
    automated_sequence = fields.Boolean()
    sequence_code = fields.Char()
    sequence_id = fields.Many2one("ir.sequence")
    manager_approval = fields.Selection([(k, k) for k in ("approver", "required")])
    requirer_document = fields.Selection([(k, k) for k in ("required", "optional")])
    has_date = fields.Selection(USE, default="no")
    has_period = fields.Selection(USE, default="no")
    has_quantity = fields.Selection(USE, default="no")
    has_amount = fields.Selection(USE, default="no")
    has_reference = fields.Selection(USE, default="no")
    has_partner = fields.Selection(USE, default="no")
    has_payment_method = fields.Selection(USE, default="no")
    has_location = fields.Selection(USE, default="no")
    has_product = fields.Selection(USE, default="no")
    image = fields.Binary(attachment=True)


class CategoryApprover(models.Model):
    _name = "approval.category.approver"
    _description = "Approval Category Approver"

    sequence = fields.Integer(default=10)
    category_id = fields.Many2one("approval.category", ondelete="cascade")
    user_id = fields.Many2one("res.users")
    required = fields.Boolean()


class Request(models.Model):
    _name = "approval.request"
    _description = "Approval Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    category_id = fields.Many2one("approval.category")
    company_id = fields.Many2one("res.company")
    partner_id = fields.Many2one("res.partner")
    request_owner_id = fields.Many2one("res.users")
    request_status = fields.Selection([s for s in SAID if s[0] != "waiting"])
    location = fields.Char()
    reference = fields.Char()
    reason = fields.Html()
    date = fields.Datetime()
    date_start = fields.Datetime()
    date_end = fields.Datetime()
    date_confirmed = fields.Datetime()
    quantity = fields.Float()
    amount = fields.Float()


class Approver(models.Model):
    _name = "approval.approver"
    _description = "Approver"

    sequence = fields.Integer(default=10)
    user_id = fields.Many2one("res.users")
    request_id = fields.Many2one("approval.request", ondelete="cascade")
    company_id = fields.Many2one("res.company")
    status = fields.Selection(SAID)
    required = fields.Boolean()


class ProductLine(models.Model):
    _name = "approval.product.line"
    _description = "Product Line"

    approval_request_id = fields.Many2one("approval.request", ondelete="cascade")
    company_id = fields.Many2one("res.company")
    product_id = fields.Many2one("product.product")
    product_uom_id = fields.Many2one("uom.uom")
    description = fields.Char()
    quantity = fields.Float(default=1)
