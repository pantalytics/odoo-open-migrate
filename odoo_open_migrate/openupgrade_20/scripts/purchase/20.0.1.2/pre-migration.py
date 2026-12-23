# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_fields = [
    ("purchase.order.line", "purchase_order_line", "product_uom_id", "uom_id"),
]


def _purchase_order_document_tax_mode(cr):
    """A choice per order now, with the default it had for the whole company"""
    openupgrade.logged_query(
        cr,
        "ALTER TABLE purchase_order ADD COLUMN IF NOT EXISTS document_tax_mode varchar",
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE purchase_order po
        SET document_tax_mode = COALESCE(rc.account_price_include, 'tax_excluded')
        FROM res_company rc WHERE rc.id = po.company_id
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_fields(env, _renamed_fields)
    _purchase_order_document_tax_mode(env.cr)
