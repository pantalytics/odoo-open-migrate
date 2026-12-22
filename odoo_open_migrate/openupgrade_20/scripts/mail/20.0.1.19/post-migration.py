# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from odoo.upgrade_code.material_symbols_icons_mapping import FA_TO_MATERIAL
from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


def _mail_activity_type_icon(cr):
    """
    Icons of activity types are Material Symbols now, by Odoo's own mapping of the ones
    of Font Awesome. An icon it does not have gets that of a to-do.
    """
    openupgrade.copy_columns(cr, {"mail_activity_type": [("icon", None, None)]})
    cr.execute("SELECT id, icon FROM mail_activity_type WHERE icon ~ '(^|\\s)fa-' ORDER BY id")
    for type_id, value in cr.fetchall():
        names = [part[3:] for part in value.split() if part.startswith("fa-")]
        icon = next((FA_TO_MATERIAL[n][0] for n in names if n in FA_TO_MATERIAL), None)
        if not icon:
            _logger.warning("Activity type %s: no icon for %s in 20.0", type_id, value)
            icon = "check"
        openupgrade.logged_query(
            cr,
            "UPDATE mail_activity_type SET icon = %s WHERE id = %s",
            (icon, type_id),
        )


@openupgrade.migrate()
def migrate(env, version):
    """
    noupdate_changes.xml is not loaded: it empties the names of the two default channels
    """
    env.ref("mail.group_mail_canned_response_admin").implied_ids += env.ref("base.group_user")
    _mail_activity_type_icon(env.cr)
