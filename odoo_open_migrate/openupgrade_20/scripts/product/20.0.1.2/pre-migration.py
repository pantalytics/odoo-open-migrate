# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_fields = [
    ("product.supplierinfo", "product_supplierinfo", "product_uom_id", "uom_id"),
]


def _product_pricelist_item(cr):
    """
    "Discount" and "Formula" became "Discount" and "Surcharge", both with all the
    settings of the formula. A discount of 19.0 ignored those settings: clear them.
    A formula on the cost used the markup, which is a negative discount now.
    """
    openupgrade.copy_columns(
        cr,
        {
            "product_pricelist_item": [
                ("compute_price", None, None),
                ("price_discount", None, None),
                ("price_surcharge", None, None),
                ("price_round", None, None),
                ("price_min_margin", None, None),
                ("price_max_margin", None, None),
            ]
        },
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE product_pricelist_item
        SET compute_price = 'discount', price_discount = percent_price,
            price_surcharge = 0, price_round = 0,
            price_min_margin = 0, price_max_margin = 0
        WHERE compute_price = 'percentage'
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE product_pricelist_item
        SET compute_price =
                CASE WHEN base = 'standard_price' THEN 'markup' ELSE 'discount' END,
            price_discount = CASE WHEN base = 'standard_price'
                THEN -COALESCE(price_markup, 0) ELSE price_discount END
        WHERE compute_price = 'formula'
        """,
    )


def _product_base_unit(env):
    """Moved from website_sale to product"""
    if openupgrade.table_exists(env.cr, "website_base_unit"):
        openupgrade.rename_models(env.cr, [("website.base.unit", "product.base.unit")])
        openupgrade.rename_tables(env.cr, [("website_base_unit", "product_base_unit")])


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_xmlids(
        env.cr, [("website_sale.group_show_uom_price", "product.group_show_uom_price")]
    )
    openupgrade.rename_fields(env, _renamed_fields)
    _product_pricelist_item(env.cr)
    _product_base_unit(env)
