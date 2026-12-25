"""Up to 17.0 folders are a model of their own, with user groups; from 18.0 they are documents."""

from odoo import fields, models
from odoo.release import version_info

NEW = version_info[0] >= 18
ACCESS = [("none", "None"), ("view", "Viewer"), ("edit", "Editor")]


class Tag(models.Model):
    _name = "documents.tag"
    _description = "Tag"

    name = fields.Char(required=True, translate=True)
    color = fields.Integer()
    sequence = fields.Integer(default=10)
    if not NEW:
        facet_id = fields.Many2one("documents.facet", ondelete="cascade")
        folder_id = fields.Many2one("documents.folder", related="facet_id.folder_id", store=True)


class Document(models.Model):
    _name = "documents.document"
    _description = "Document"
    _inherit = [
        "mail.thread",
        "mail.activity.mixin",
        *(["mail.alias.mixin.optional"] if NEW else []),
    ]

    name = fields.Char()
    type = fields.Selection([("url", "URL"), ("binary", "File"), ("folder", "Folder")])
    folder_id = fields.Many2one("documents.document" if NEW else "documents.folder")
    active = fields.Boolean(default=True)
    owner_id = fields.Many2one("res.users")
    partner_id = fields.Many2one("res.partner")
    company_id = fields.Many2one("res.company")
    attachment_id = fields.Many2one("ir.attachment", ondelete="cascade")
    res_model = fields.Char()
    res_id = fields.Many2oneReference(model_field="res_model")
    url = fields.Char()
    lock_uid = fields.Many2one("res.users")
    handler = fields.Selection([("spreadsheet", "Spreadsheet")])
    thumbnail = fields.Binary(attachment=True)
    tag_ids = fields.Many2many("documents.tag", "document_tag_rel")
    favorited_ids = fields.Many2many("res.users")
    if NEW:
        access_internal = fields.Selection(ACCESS, default="none")
        access_via_link = fields.Selection(ACCESS, default="none")
        document_token = fields.Char()
        sequence = fields.Integer(default=10)
        shortcut_document_id = fields.Many2one("documents.document")
        requestee_partner_id = fields.Many2one("res.partner")
        access_ids = fields.One2many("documents.access", "document_id")

        def _alias_get_creation_values(self):
            values = super()._alias_get_creation_values()
            values["alias_model_id"] = self.env["ir.model"]._get_id("documents.document")
            return values


if NEW:

    class Access(models.Model):
        _name = "documents.access"
        _description = "Access"

        document_id = fields.Many2one("documents.document", ondelete="cascade")
        partner_id = fields.Many2one("res.partner", ondelete="cascade")
        role = fields.Selection([("view", "Viewer"), ("edit", "Editor")])
        last_access_date = fields.Datetime()
        expiration_date = fields.Datetime()

else:

    class Folder(models.Model):
        _name = "documents.folder"
        _description = "Workspace"
        _parent_name = "parent_folder_id"

        name = fields.Char(required=True, translate=True)
        parent_folder_id = fields.Many2one("documents.folder", ondelete="cascade")
        company_id = fields.Many2one("res.company")
        sequence = fields.Integer(default=10)
        group_ids = fields.Many2many("res.groups")
        read_group_ids = fields.Many2many("res.groups", "documents_folder_read_groups")
        user_specific = fields.Boolean()
        user_specific_write = fields.Boolean()

    class Facet(models.Model):
        _name = "documents.facet"
        _description = "Tag Category"

        name = fields.Char(required=True, translate=True)
        folder_id = fields.Many2one("documents.folder", ondelete="cascade")

    class Share(models.Model):
        _name = "documents.share"
        _description = "Share"

        name = fields.Char()
        folder_id = fields.Many2one("documents.folder")
        access_token = fields.Char()
