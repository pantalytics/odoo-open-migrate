from odoo import fields, models


class Document(models.Model):
    _inherit = "documents.document"

    spreadsheet_snapshot = fields.Binary(attachment=True)


class Template(models.Model):
    _name = "spreadsheet.template"
    _description = "Spreadsheet Template"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=100)
    spreadsheet_binary_data = fields.Binary(attachment=True)
