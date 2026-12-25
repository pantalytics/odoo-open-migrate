"""From 19.0 a template holds more than one document; before, it is one attachment."""

from odoo import fields, models
from odoo.release import version_info

NEW = version_info[0] >= 19


class TemplateTag(models.Model):
    _name = "sign.template.tag"
    _description = "Tag"

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()


class Role(models.Model):
    _name = "sign.item.role"
    _description = "Role"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    auth_method = fields.Selection([("sms", "SMS")])


class ItemType(models.Model):
    _name = "sign.item.type"
    _description = "Item Type"

    name = fields.Char(required=True, translate=True)
    item_type = fields.Selection(
        [(k, k) for k in ("signature", "initial", "text", "textarea", "checkbox", "selection")]
    )
    auto_field = fields.Char()
    placeholder = fields.Char(translate=True)


class Option(models.Model):
    _name = "sign.item.option"
    _description = "Option"

    value = fields.Text()


class Template(models.Model):
    _name = "sign.template"
    _description = "Template"
    _inherit = ["mail.thread"]

    name = fields.Char()
    active = fields.Boolean(default=True)
    user_id = fields.Many2one("res.users", default=lambda s: s.env.user)
    color = fields.Integer()
    message = fields.Html()
    signature_request_validity = fields.Integer()
    redirect_url = fields.Char()
    tag_ids = fields.Many2many("sign.template.tag")
    authorized_ids = fields.Many2many("res.users", "sign_template_authorized_users_rel")
    group_ids = fields.Many2many("res.groups")
    if NEW:
        model_id = fields.Many2one("ir.model")
    else:
        attachment_id = fields.Many2one("ir.attachment", ondelete="cascade")


if NEW:

    class Document(models.Model):
        _name = "sign.document"
        _description = "Document"

        template_id = fields.Many2one("sign.template", ondelete="cascade")
        attachment_id = fields.Many2one("ir.attachment", ondelete="cascade")
        sequence = fields.Integer(default=10)
        num_pages = fields.Integer()

    class CompletedDocument(models.Model):
        _name = "sign.completed.document"
        _description = "Completed Document"

        sign_request_id = fields.Many2one("sign.request", ondelete="cascade")
        document_id = fields.Many2one("sign.document")
        file = fields.Binary(attachment=True)


class Item(models.Model):
    _name = "sign.item"
    _description = "Field"

    if NEW:
        document_id = fields.Many2one("sign.document", ondelete="cascade")
        name = fields.Char(translate=True)
    else:
        template_id = fields.Many2one("sign.template", ondelete="cascade")
        name = fields.Char()
    type_id = fields.Many2one("sign.item.type")
    responsible_id = fields.Many2one("sign.item.role", ondelete="restrict")
    option_ids = fields.Many2many("sign.item.option", "sign_item_option_rel")
    required = fields.Boolean(default=True)
    page = fields.Integer(default=1)
    posX = fields.Float(digits=(4, 3))
    posY = fields.Float(digits=(4, 3))
    width = fields.Float(digits=(4, 3))
    height = fields.Float(digits=(4, 3))


class Request(models.Model):
    _name = "sign.request"
    _description = "Request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _rec_name = "reference"

    reference = fields.Char(required=True)
    subject = fields.Char()
    if NEW:
        reference_doc = fields.Reference(
            [(k, k) for k in ("res.partner", "sale.order", "helpdesk.ticket", "account.asset")]
        )
    else:
        completed_document = fields.Binary(attachment=True)
    template_id = fields.Many2one("sign.template")
    state = fields.Selection(
        [(k, k) for k in ("shared", "sent", "signed", "canceled", "expired")], default="sent"
    )
    active = fields.Boolean(default=True)
    completion_date = fields.Date()
    communication_company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    validity = fields.Date()
    reminder = fields.Integer()
    reminder_enabled = fields.Boolean()
    message = fields.Html()
    access_token = fields.Char()
    template_tags = fields.Many2many("sign.template.tag")
    completed_document_attachment_ids = fields.Many2many(
        "ir.attachment", "sign_request_completed_document_rel"
    )


class RequestItem(models.Model):
    _name = "sign.request.item"
    _description = "Signer"

    sign_request_id = fields.Many2one("sign.request", ondelete="cascade")
    partner_id = fields.Many2one("res.partner", ondelete="restrict")
    role_id = fields.Many2one("sign.item.role")
    state = fields.Selection([(k, k) for k in ("sent", "refused", "completed", "canceled")])
    signing_date = fields.Date()
    signer_email = fields.Char()
    sms_number = fields.Char()
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    signature = fields.Binary(attachment=False)


class Value(models.Model):
    _name = "sign.request.item.value"
    _description = "Value"

    sign_request_item_id = fields.Many2one("sign.request.item", ondelete="cascade")
    sign_item_id = fields.Many2one("sign.item", ondelete="cascade")
    value = fields.Text()


class Log(models.Model):
    _name = "sign.log"
    _description = "Log"

    sign_request_id = fields.Many2one("sign.request", ondelete="cascade")
    sign_request_item_id = fields.Many2one("sign.request.item")
    user_id = fields.Many2one("res.users")
    partner_id = fields.Many2one("res.partner")
    log_date = fields.Datetime()
    action = fields.Selection(
        [(k, k) for k in ("create", "open", "save", "sign", "refuse", "cancel", "update_mail")]
    )
    ip = fields.Char()
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    log_hash = fields.Char()
    request_state = fields.Char()


class ActivityType(models.Model):
    _inherit = "mail.activity.type"

    category = fields.Selection(selection_add=[("sign_request", "Request Signature")])
