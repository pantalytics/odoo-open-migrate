from odoo import fields, models
from odoo.release import version_info

PERMISSION = [("none", "No access"), ("read", "Can read"), ("write", "Can edit")]


class Cover(models.Model):
    _name = "knowledge.cover"
    _description = "Cover"

    attachment_id = fields.Many2one("ir.attachment", ondelete="cascade")


class Article(models.Model):
    _name = "knowledge.article"
    _description = "Article"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char()
    icon = fields.Char()
    body = fields.Html(sanitize=False)
    parent_id = fields.Many2one("knowledge.article", ondelete="cascade")
    sequence = fields.Integer()
    active = fields.Boolean(default=True)
    category = fields.Selection([(k, k) for k in ("workspace", "private", "shared")])
    internal_permission = fields.Selection(PERMISSION)
    is_desynchronized = fields.Boolean()
    is_article_item = fields.Boolean()
    article_properties_definition = fields.PropertiesDefinition()
    article_properties = fields.Properties(definition="parent_id.article_properties_definition")
    cover_image_id = fields.Many2one("knowledge.cover")
    last_edition_uid = fields.Many2one("res.users")
    last_edition_date = fields.Datetime()
    if version_info[0] >= 17:
        inherited_permission = fields.Selection(PERMISSION)
        is_template = fields.Boolean()
        template_name = fields.Char(translate=True)
        to_delete = fields.Boolean()


class Member(models.Model):
    _name = "knowledge.article.member"
    _description = "Member"

    article_id = fields.Many2one("knowledge.article", ondelete="cascade")
    partner_id = fields.Many2one("res.partner", ondelete="cascade")
    permission = fields.Selection(PERMISSION)


class Favorite(models.Model):
    _name = "knowledge.article.favorite"
    _description = "Favorite"

    article_id = fields.Many2one("knowledge.article", ondelete="cascade")
    user_id = fields.Many2one("res.users", ondelete="cascade")
    sequence = fields.Integer()
