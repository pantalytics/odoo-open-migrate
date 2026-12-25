from odoo import fields, models
from odoo.release import version_info


class Revision(models.Model):
    _name = "spreadsheet.revision"
    _description = "Spreadsheet Revision"

    active = fields.Boolean(default=True)
    res_model = fields.Char()
    res_id = fields.Many2oneReference(model_field="res_model")
    commands = fields.Char()
    if version_info[0] >= 18:
        revision_uuid = fields.Char()
        parent_revision_id = fields.Many2one("spreadsheet.revision")
    else:
        parent_revision_id = fields.Integer()


class Mixin(models.AbstractModel):
    _inherit = "spreadsheet.mixin" if version_info[0] >= 17 else "base"

    if version_info[0] >= 17:
        spreadsheet_snapshot = fields.Binary(attachment=True)
