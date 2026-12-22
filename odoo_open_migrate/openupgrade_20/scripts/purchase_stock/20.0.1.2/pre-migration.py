# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_fields = [
    (
        "purchase.order.line",
        "purchase_order_line",
        "location_final_id",
        "forecasted_location_id",
    ),
]


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_fields(env, _renamed_fields)
    openupgrade.copy_columns(env.cr, {"res_company": [("days_to_purchase", None, None)]})
    openupgrade.logged_query(
        env.cr,
        """
        ALTER TABLE res_company
        ALTER COLUMN days_to_purchase TYPE int4 USING CEIL(days_to_purchase)::int4
        """,
    )
