# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)

_networks = [
    "discord",
    "facebook",
    "github",
    "instagram",
    "linkedin",
    "tiktok",
    "twitter",
    "youtube",
]


def _social_media(cr):
    """
    The social media accounts are the company's now, not the website's. The account of a
    website goes to its company, unless that has another one: name those
    """
    for network in _networks:
        column = f"social_{network}"
        cr.execute(
            f"""
            SELECT w.id, w.{column}, w.company_id, rc.{column}
            FROM website w JOIN res_company rc ON rc.id = w.company_id
            WHERE w.{column} <> '' ORDER BY w.sequence, w.id
            """
        )
        accounts = {}
        for website_id, account, company_id, current in cr.fetchall():
            current = accounts.get(company_id) or current
            if not current:
                accounts[company_id] = account
                openupgrade.logged_query(
                    cr,
                    f"UPDATE res_company SET {column} = %s WHERE id = %s",
                    (account, company_id),
                )
            elif current != account:
                _logger.warning(
                    "Website %s had its own %s account, %s. 20.0 uses the company's.",
                    website_id,
                    network,
                    account,
                )


@openupgrade.migrate()
def migrate(env, version):
    _social_media(env.cr)
