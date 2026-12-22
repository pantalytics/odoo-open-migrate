# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    """The template a company starts its quotations with is a default value now"""
    env.cr.execute(
        """
        SELECT id, sale_order_template_id FROM res_company
        WHERE sale_order_template_id IS NOT NULL
        """
    )
    for company_id, template_id in env.cr.fetchall():
        env["ir.default"].set(
            "sale.order", "sale_order_template_id", template_id, company_id=company_id
        )
