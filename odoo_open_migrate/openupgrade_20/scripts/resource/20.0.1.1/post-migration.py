# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    """
    The days per week are new, and for a calendar that is not fixed a user fills them in.
    The hours per day follow from them: without days, the first change makes those 0
    """
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE resource_calendar
        SET days_per_week = ROUND((hours_per_week / hours_per_day)::numeric, 5)
        WHERE calendar_type <> 'fixed' AND COALESCE(days_per_week, 0) = 0
            AND hours_per_day > 0
        """,
    )
