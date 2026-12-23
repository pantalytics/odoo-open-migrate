# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    """No online payment is a prepayment of 0% now"""
    openupgrade.copy_columns(env.cr, {"sale_order_template": [("prepayment_percent", None, None)]})
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE sale_order_template SET prepayment_percent = 0
        WHERE require_payment IS NOT TRUE AND prepayment_percent <> 0
        """,
    )
