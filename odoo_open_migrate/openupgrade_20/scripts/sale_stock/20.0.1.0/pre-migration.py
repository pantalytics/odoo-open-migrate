# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.copy_columns(env.cr, {"res_company": [("security_lead", None, None)]})
    openupgrade.logged_query(
        env.cr,
        """
        ALTER TABLE res_company
        ALTER COLUMN security_lead TYPE int4 USING CEIL(security_lead)::int4
        """,
    )
