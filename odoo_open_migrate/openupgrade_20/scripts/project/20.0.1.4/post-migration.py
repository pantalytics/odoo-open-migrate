# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _project_email_cc(env):
    """
    The addresses in copy are on the messages now. Those of 19.0 were on the task and
    the update: keep them as a note
    """
    for table, model in (
        ("project_task", "project.task"),
        ("project_update", "project.update"),
    ):
        if not openupgrade.column_exists(env.cr, table, "email_cc"):
            continue
        env.cr.execute(f"SELECT id, email_cc FROM {table} WHERE TRIM(email_cc) <> ''")
        bodies = {record_id: f"Email cc: {cc}" for record_id, cc in env.cr.fetchall()}
        env[model].browse(bodies)._message_log_batch(bodies)


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.load_data(env, "project", "20.0.1.4/noupdate_changes.xml")
    _project_email_cc(env)
