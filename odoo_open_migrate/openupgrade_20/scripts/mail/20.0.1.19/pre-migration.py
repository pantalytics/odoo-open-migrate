# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _mail_message_bookmarks(cr):
    openupgrade.rename_tables(
        cr,
        [
            (
                "mail_message_res_partner_starred_rel",
                "mail_message_res_partner_bookmarked_rel",
            )
        ],
    )


def _mail_activity_type_next(cr):
    """
    One suggested activity instead of several, and none that is planned by itself: that
    one becomes the suggestion
    """
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE mail_activity_type
        ADD COLUMN IF NOT EXISTS suggested_next_type_id int4
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE mail_activity_type mat
        SET suggested_next_type_id = CASE
            WHEN mat.chaining_type = 'trigger' THEN mat.triggered_next_type_id
            ELSE (
                SELECT next.id FROM mail_activity_rel rel
                JOIN mail_activity_type next ON next.id = rel.recommended_id
                WHERE rel.activity_id = mat.id
                ORDER BY next.sequence, next.id LIMIT 1
            ) END
        """,
    )


def _ir_actions_server_mail_post(cr):
    """
    "Send email as" is gone: 20.0 posts a message that the followers get. An action that
    only made a note, or only sent an email, would then reach other people, so it
    becomes code that does what it did.
    """
    for method, code in (
        (
            "note",
            "records.message_post_with_source(template, message_type='auto_comment', "
            "subtype_xmlid='mail.mt_note')",
        ),
        ("email", "template.send_mail_batch(records.ids, force_send=False)"),
    ):
        openupgrade.logged_query(
            cr,
            """
            UPDATE ir_act_server
            SET state = 'code',
                code = 'template = env["mail.template"].browse(' || template_id || E')\n'
                    || %s
            WHERE state = 'mail_post' AND mail_post_method = %s
                AND template_id IS NOT NULL
            """,
            (code, method),
        )


@openupgrade.migrate()
def migrate(env, version):
    _mail_message_bookmarks(env.cr)
    _mail_activity_type_next(env.cr)
    _ir_actions_server_mail_post(env.cr)
