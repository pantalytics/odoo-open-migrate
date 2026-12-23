# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from markupsafe import Markup
from odoo.tools import format_amount, format_date, format_datetime
from openupgradelib import openupgrade


def _format(env, value, tracking):
    """The value as the chatter of 19.0 showed it"""
    field_type = tracking["ttype"]
    if field_type == "boolean":
        return env._("Yes") if value else env._("No")
    if value is None or value == "":
        return env._("None")
    if field_type == "date":
        return format_date(env, value)
    if field_type == "datetime":
        return format_datetime(env, value)
    if field_type == "monetary" and tracking["currency_id"]:
        return format_amount(env, value, env["res.currency"].browse(tracking["currency_id"]))
    return str(value)


def _column(field_type):
    """Which column of a tracking value has the value"""
    return {
        "integer": "integer",
        "boolean": "integer",
        "float": "float",
        "monetary": "float",
        "text": "text",
        "date": "datetime",
        "datetime": "datetime",
    }.get(field_type, "char")


@openupgrade.migrate()
def migrate(env, version):
    """
    The chatter showed the changes of a record from mail.tracking.value. In 20.0 they are
    text in the message, and the model is in the optional module mail_tracking: without
    this, the history of every record would be empty messages. The table itself stays.
    """
    env.cr.execute(
        """
        SELECT mtv.*,
            COALESCE(f.ttype, mtv.field_info ->> 'type', 'char') AS ttype,
            COALESCE(f.field_description ->> 'en_US', mtv.field_info ->> 'desc', '')
                AS label
        FROM mail_tracking_value mtv
        LEFT JOIN ir_model_fields f ON f.id = mtv.field_id
        ORDER BY mtv.mail_message_id, mtv.id
        """
    )
    lines = {}
    for tracking in env.cr.dictfetchall():
        column = _column(tracking["ttype"])
        lines.setdefault(tracking["mail_message_id"], []).append(
            Markup("<li>%s: %s → <b>%s</b></li>")
            % (
                tracking["label"],
                _format(env, tracking[f"old_value_{column}"], tracking),
                _format(env, tracking[f"new_value_{column}"], tracking),
            )
        )
    for message_id, items in lines.items():
        env.cr.execute(
            "UPDATE mail_message SET body = COALESCE(body, '') || %s WHERE id = %s",
            (str(Markup("<ul>%s</ul>") % Markup().join(items)), message_id),
        )
    env["mail.message"].invalidate_model(["body"])
