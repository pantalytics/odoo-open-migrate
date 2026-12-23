# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


@openupgrade.migrate()
def migrate(env, version):
    """
    A localization that gets installed with the upgrade wants to give the main company
    its chart of accounts, once everything is loaded. A company that had none in 19.0
    did not ask for one: leave that to a user.
    """
    if hasattr(env.registry, "_auto_install_template"):
        del env.registry._auto_install_template
        _logger.info("The main company has no chart of accounts and does not get one")
