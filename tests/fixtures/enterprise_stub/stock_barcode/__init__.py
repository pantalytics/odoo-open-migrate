from odoo import fields, models


class PickingType(models.Model):
    _inherit = "stock.picking.type"

    barcode_allow_extra_product = fields.Boolean(default=True)
    barcode_validation_after_dest_location = fields.Boolean()
    barcode_validation_all_product_packed = fields.Boolean()
    barcode_validation_full = fields.Boolean(default=True)
    restrict_put_in_pack = fields.Selection([(k, k) for k in ("mandatory", "optional", "no")])
    restrict_scan_dest_location = fields.Selection(
        [(k, k) for k in ("mandatory", "optional", "no")]
    )
    restrict_scan_product = fields.Boolean()
    restrict_scan_source_location = fields.Selection([(k, k) for k in ("no", "mandatory")])
    restrict_scan_tracking_number = fields.Selection([(k, k) for k in ("mandatory", "optional")])
    show_reserved_sns = fields.Boolean()


class MoveLine(models.Model):
    _inherit = "stock.move.line"

    location_processed = fields.Boolean()
