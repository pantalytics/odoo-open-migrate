# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _res_company_category_defaults(env):
    """
    The valuation settings of a company are the defaults of the product category now.
    19.0 kept both, but only the default counts from here on.
    """
    for column, field_name in (
        ("cost_method", "property_cost_method"),
        ("inventory_valuation", "property_valuation"),
        ("account_stock_valuation_id", "property_stock_valuation_account_id"),
        ("account_stock_journal_id", "property_stock_journal"),
    ):
        env.cr.execute(f"SELECT id, {column} FROM res_company WHERE {column} IS NOT NULL")
        for company_id, value in env.cr.fetchall():
            current = env["ir.default"]._get("product.category", field_name, company_id=company_id)
            if current != value:
                env["ir.default"].set("product.category", field_name, value, company_id=company_id)


def _product_value(cr):
    """`value` was the new unit cost, or the new value of a move; each has a field now"""
    openupgrade.logged_query(cr, "UPDATE product_value SET new_cost = value WHERE move_id IS NULL")
    openupgrade.logged_query(
        cr, "UPDATE product_value SET new_value = value WHERE move_id IS NOT NULL"
    )


@openupgrade.migrate()
def migrate(env, version):
    _res_company_category_defaults(env)
    _product_value(env.cr)
