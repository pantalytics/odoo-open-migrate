# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_fields = [
    ("stock.move", "stock_move", "product_uom", "uom_id"),
    ("stock.move", "stock_move", "location_final_id", "forecasted_location_id"),
    ("stock.move.line", "stock_move_line", "product_uom_id", "uom_id"),
    (
        "stock.picking.type",
        "stock_picking_type",
        "auto_show_reception_report",
        "auto_show_allocation_report",
    ),
]


def _product_template_tracking(cr):
    """Not tracked is an empty value now"""
    openupgrade.logged_query(cr, "ALTER TABLE product_template ALTER COLUMN tracking DROP NOT NULL")
    openupgrade.logged_query(
        cr, "UPDATE product_template SET tracking = NULL WHERE tracking = 'none'"
    )


def _column_types(cr):
    """The ORM would leave these columns and start empty ones"""
    openupgrade.copy_columns(
        cr,
        {
            "res_company": [("horizon_days", None, None)],
            "stock_scrap_reason_tag": [("color", None, None)],
        },
    )
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE res_company
        ALTER COLUMN horizon_days TYPE int4 USING CEIL(horizon_days)::int4
        """,
    )
    openupgrade.logged_query(
        cr,
        r"""
        ALTER TABLE stock_scrap_reason_tag ALTER COLUMN color TYPE int4
        USING CASE WHEN color ~ '^\d{1,2}$' THEN color::int4 END
        """,
    )


def _res_company_picking_policy(cr):
    """The default of sales orders moved to the company"""
    openupgrade.logged_query(
        cr, "ALTER TABLE res_company ADD COLUMN IF NOT EXISTS picking_policy varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_company rc SET picking_policy = COALESCE((
            SELECT d.json_value::jsonb #>> '{}' FROM ir_default d
            JOIN ir_model_fields f ON f.id = d.field_id
            WHERE f.model = 'sale.order' AND f.name = 'picking_policy'
                AND d.user_id IS NULL AND d.condition IS NULL
                AND (d.company_id IS NULL OR d.company_id = rc.id)
            ORDER BY d.company_id NULLS LAST LIMIT 1
        ), 'direct')
        """,
    )


def _stock_scrap(cr):
    """A scrap that was done is its move; a draft one gets a move in the post script"""
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE stock_move
            ADD COLUMN IF NOT EXISTS is_scrap bool,
            ADD COLUMN IF NOT EXISTS should_replenish_scrapped bool
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE stock_move sm
        SET is_scrap = TRUE,
            should_replenish_scrapped = ss.should_replenish,
            reference = ss.name
        FROM stock_scrap ss WHERE ss.id = sm.scrap_id
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_fields(env, _renamed_fields)
    _product_template_tracking(env.cr)
    _column_types(env.cr)
    _res_company_picking_policy(env.cr)
    _stock_scrap(env.cr)
