# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.logged_query(
        env.cr,
        "ALTER TABLE project_collaborator ADD COLUMN IF NOT EXISTS access_mode varchar",
    )
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE project_collaborator
        SET access_mode = CASE WHEN limited_access THEN 'edit' ELSE 'advanced_edit' END
        """,
    )
