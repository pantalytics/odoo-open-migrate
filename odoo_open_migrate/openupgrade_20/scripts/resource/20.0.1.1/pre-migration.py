# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _resource_calendar(cr):
    """
    Flexible hours have no attendances anymore. Two alternating weeks are dated
    attendances that come back every second week.
    """
    openupgrade.logged_query(
        cr, "ALTER TABLE resource_calendar ADD COLUMN IF NOT EXISTS calendar_type varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE resource_calendar SET calendar_type = CASE
            WHEN flexible_hours OR schedule_type = 'flexible' THEN 'undefined'
            WHEN two_weeks_calendar THEN 'variable'
            ELSE 'fixed' END
        """,
    )
    openupgrade.logged_query(cr, "ALTER TABLE res_company ADD COLUMN IF NOT EXISTS tz varchar")
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_company rc SET tz = cal.tz
        FROM resource_calendar cal
        WHERE cal.id = rc.resource_calendar_id AND rc.tz IS NULL
        """,
    )


def _resource_calendar_attendance(cr):
    """
    Lunch and the titles of the weeks were lines too. A calendar based on durations has
    no hours. 19.0 numbered the weeks from the year 1: 2000-01-03 is the Monday of a
    second week (type 1), the Monday after it of a first week (type 0).
    """
    openupgrade.logged_query(
        cr,
        """
        CREATE TABLE openupgrade_legacy_20_0_resource_calendar_attendance
        AS (SELECT * FROM resource_calendar_attendance)
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        DELETE FROM resource_calendar_attendance
        WHERE day_period = 'lunch' OR display_type IS NOT NULL
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE resource_calendar_attendance att SET hour_from = 0, hour_to = 0
        FROM resource_calendar cal
        WHERE cal.id = att.calendar_id AND cal.duration_based
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE resource_calendar_attendance
            ADD COLUMN IF NOT EXISTS date date,
            ADD COLUMN IF NOT EXISTS recurrency bool,
            ADD COLUMN IF NOT EXISTS recurrency_type varchar,
            ADD COLUMN IF NOT EXISTS recurrency_interval int4,
            ADD COLUMN IF NOT EXISTS recurrency_end_type varchar
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE resource_calendar_attendance att
        SET date = DATE '2000-01-03' + att.dayofweek::int
                + CASE WHEN att.week_type = '0' THEN 7 ELSE 0 END,
            recurrency = TRUE,
            recurrency_type = 'weeks',
            recurrency_interval = 2,
            recurrency_end_type = 'forever'
        FROM resource_calendar cal
        WHERE cal.id = att.calendar_id AND cal.calendar_type = 'variable'
        """,
    )


def _resource_calendar_leaves(cr):
    openupgrade.logged_query(
        cr,
        "ALTER TABLE resource_calendar_leaves ADD COLUMN IF NOT EXISTS count_as varchar",
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE resource_calendar_leaves SET count_as =
            CASE WHEN time_type = 'other' THEN 'working_time' ELSE 'absence' END
        """,
    )


def _resource_resource_calendar(cr):
    """
    No calendar meant fully flexible. A calendar is required now, and one without any
    hours means the same: make one for every company that needs it
    """
    openupgrade.logged_query(
        cr,
        """
        INSERT INTO resource_calendar (
            name, active, company_id, calendar_type, schedule_type, tz,
            hours_per_day, hours_per_week,
            create_uid, create_date, write_uid, write_date
        )
        SELECT 'Fully flexible', TRUE, r.company_id, 'undefined', 'flexible',
            COALESCE(MIN(r.tz), 'UTC'), 0, 0,
            1, now() at time zone 'UTC', 1, now() at time zone 'UTC'
        FROM resource_resource r WHERE r.calendar_id IS NULL GROUP BY r.company_id
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE resource_resource r SET calendar_id = (
            SELECT MAX(cal.id) FROM resource_calendar cal
            WHERE cal.name = 'Fully flexible' AND cal.calendar_type = 'undefined'
                AND cal.company_id IS NOT DISTINCT FROM r.company_id
        )
        WHERE r.calendar_id IS NULL
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    _resource_calendar(env.cr)
    _resource_calendar_attendance(env.cr)
    _resource_calendar_leaves(env.cr)
    _resource_resource_calendar(env.cr)
