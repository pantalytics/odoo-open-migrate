# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


@openupgrade.migrate()
def migrate(env, version):
    """
    "Subcontract Service" was a checkbox per company. It is one of the things an order
    can create now, one per product for all companies, and not with a reinvoiced cost.
    """
    env.cr.execute(
        """
        SELECT pt.id, pt.service_tracking, pt.reinvoice_policy,
            COALESCE(pt.company_id IS NOT NULL OR NOT EXISTS (
                SELECT 1 FROM res_company rc
                WHERE COALESCE(pt.service_to_purchase ->> rc.id::text, 'false') <> 'true'
            ), FALSE)
        FROM product_template pt
        WHERE pt.type = 'service' AND EXISTS (
            SELECT 1 FROM jsonb_each_text(pt.service_to_purchase) t WHERE t.value = 'true'
        )
        ORDER BY pt.id
        """
    )
    template_ids = []
    for template_id, tracking, reinvoice, all_companies in env.cr.fetchall():
        if (tracking or "no") != "no" or (reinvoice or "no") != "no":
            _logger.warning(
                "Service %s was subcontracted, and also has service_tracking %s and "
                "reinvoice_policy %s. 20.0 allows one of these: its orders no longer make "
                "a purchase order, choose by hand.",
                template_id,
                tracking,
                reinvoice,
            )
            continue
        if not all_companies:
            _logger.warning(
                "Service %s was subcontracted in some companies, now it is in all",
                template_id,
            )
        template_ids.append(template_id)
    if template_ids:
        openupgrade.logged_query(
            env.cr,
            """
            UPDATE product_template
            SET service_tracking = 'subcontract', purchase_ok = TRUE WHERE id IN %s
            """,
            (tuple(template_ids),),
        )
