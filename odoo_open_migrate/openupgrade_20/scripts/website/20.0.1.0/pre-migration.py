# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _website_menu(cr):
    """The address of a menu is that of its page, or else the one a user typed"""
    openupgrade.logged_query(
        cr, "ALTER TABLE website_menu ADD COLUMN IF NOT EXISTS manual_url varchar"
    )
    openupgrade.logged_query(cr, "UPDATE website_menu SET manual_url = url WHERE page_id IS NULL")


def _website_page(cr):
    """
    A page has its own name now, no longer that of its view. The publishing date hid a
    page until then; now such a page is unpublished and gets published at that time.
    """
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE website_page
            ADD COLUMN IF NOT EXISTS name jsonb,
            ADD COLUMN IF NOT EXISTS publish_on timestamp,
            ADD COLUMN IF NOT EXISTS published_date timestamp
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE website_page wp SET name = jsonb_build_object('en_US', v.name)
        FROM ir_ui_view v WHERE v.id = wp.view_id AND wp.name IS NULL
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE website_page SET published_date = date_publish
        WHERE date_publish <= now() at time zone 'UTC'
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE website_page SET publish_on = date_publish, is_published = FALSE
        WHERE date_publish > now() at time zone 'UTC' AND is_published
        """,
    )


def _visibility(cr):
    """Public was an empty value"""
    openupgrade.logged_query(
        cr,
        """
        UPDATE ir_ui_view SET visibility = 'public'
        WHERE COALESCE(visibility, '') = ''
        """,
    )


def _website_rewrite(cr):
    """Both are required now. A redirect from nowhere did nothing: archive it"""
    openupgrade.logged_query(
        cr,
        "UPDATE website_rewrite SET redirect_type = '301' WHERE redirect_type IS NULL",
    )
    openupgrade.logged_query(
        cr,
        "UPDATE website_rewrite SET url_from = '/', active = FALSE WHERE url_from IS NULL",
    )


@openupgrade.migrate()
def migrate(env, version):
    _website_menu(env.cr)
    _website_page(env.cr)
    _visibility(env.cr)
    _website_rewrite(env.cr)
