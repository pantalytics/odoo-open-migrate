# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def _res_partner_bank(env):
    """
    The accounts were there before the clearing labels were loaded, so the computed
    label is empty where it is required: compute it again
    """
    accounts = (
        env["res.partner.bank"]
        .with_context(active_test=False)
        .search([("clearing_label_id", "=", False)])
    )
    for field_name in ("country_id", "clearing_label_id"):
        env.add_to_compute(accounts._fields[field_name], accounts)
        accounts._recompute_recordset([field_name])


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.load_data(env, "base", "20.0.1.3/noupdate_changes.xml")
    _res_partner_bank(env)
