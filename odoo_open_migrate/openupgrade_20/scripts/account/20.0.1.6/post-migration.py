# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


def _res_company_category_defaults(env):
    """
    The income and expense account of a company are the default of the product category
    now. 19.0 kept both, but only the default counts from here on.
    """
    for column, field_name in (
        ("income_account_id", "property_account_income_categ_id"),
        ("expense_account_id", "property_account_expense_categ_id"),
    ):
        env.cr.execute(f"SELECT id, {column} FROM res_company WHERE {column} IS NOT NULL")
        for company_id, value in env.cr.fetchall():
            if not env["ir.default"]._get("product.category", field_name, company_id=company_id):
                env["ir.default"].set("product.category", field_name, value, company_id=company_id)


def _account_journal_group(env):
    """
    A ledger group listed the journals it leaves out, now a journal is in one group or
    in none. A journal that only one of the company's groups had in it goes in that
    group; one that several groups had cannot, and stays in the general ledger.
    """
    env.cr.execute(
        """
        SELECT aj.id, array_agg(ajg.id ORDER BY ajg.sequence, ajg.id)
        FROM account_journal aj
        JOIN account_journal_group ajg
            ON ajg.company_id IS NULL OR ajg.company_id = aj.company_id
        WHERE NOT EXISTS (
            SELECT 1 FROM account_journal_account_journal_group_rel rel
            WHERE rel.account_journal_id = aj.id
                AND rel.account_journal_group_id = ajg.id
        )
        GROUP BY aj.id
        """
    )
    for journal_id, group_ids in env.cr.fetchall():
        if len(group_ids) == 1:
            openupgrade.logged_query(
                env.cr,
                "UPDATE account_journal SET journal_group_id = %s WHERE id = %s",
                (group_ids[0], journal_id),
            )
        else:
            _logger.warning(
                "Journal %s was in the ledger groups %s. 20.0 allows one: choose it by hand.",
                journal_id,
                group_ids,
            )


def _account_group(env):
    """
    The groups of accounts are accounts now, archived ones, that other accounts have as
    their parent. A group gets the type of the last account in it, as Odoo did in its
    own charts of accounts. A group without accounts showed nowhere and is left out.
    """
    env.cr.execute(
        """
        SELECT id, name, company_id, code_prefix_start, code_prefix_end
        FROM account_group
        WHERE code_prefix_start <> ''
        ORDER BY company_id, char_length(code_prefix_start), code_prefix_start, id
        """
    )
    groups_by_company = {}
    for group in env.cr.dictfetchall():
        group["end"] = group["code_prefix_end"] or group["code_prefix_start"]
        groups_by_company.setdefault(group["company_id"], []).append(group)
    for company_id, groups in groups_by_company.items():
        _account_group_company(env, company_id, groups)


def _find_group(groups, code, shorter_than=None):
    """The group with the longest prefix that has this code in it"""
    found = None
    for group in groups:
        size = len(group["code_prefix_start"])
        if shorter_than and size >= shorter_than:
            break
        if group["code_prefix_start"] <= code[:size] <= group["end"]:
            found = group
    return found


def _account_group_company(env, company_id, groups):
    Account = (
        env["account.account"]
        .with_company(company_id)
        .with_context(active_test=False, tracking_disable=True)
    )
    accounts = Account.search([("company_ids", "in", company_id)]).filtered("code")
    accounts = accounts.sorted("code")
    codes = set(accounts.mapped("code"))
    by_group = {}
    for account in accounts:
        group = _find_group(groups, account.code)
        if group:
            by_group.setdefault(group["id"], []).append(account)
    # From the bottom up, as a group takes its type from the groups in it too
    for group in reversed(groups):
        parent = _find_group(groups, group["code_prefix_start"], len(group["code_prefix_start"]))
        group["parent"] = parent
        if by_group.get(group["id"]):
            group["last"] = max(
                by_group[group["id"]] + group.get("lasts", []), key=lambda a: a.code
            )
        elif group.get("lasts"):
            group["last"] = max(group["lasts"], key=lambda a: a.code)
        if parent and group.get("last"):
            parent.setdefault("lasts", []).append(group["last"])
    for group in groups:
        if not group.get("last"):
            _logger.info("Account group %s has no accounts, left out", group["id"])
            continue
        start, end = group["code_prefix_start"], group["end"]
        code = start if start == end else f"{start}-{end}"
        account_type = group["last"].account_type
        parent = group["parent"]
        group["account"] = Account.create(
            {
                "name": next(iter(group["name"].values())),
                "code": False if code in codes else code,
                "account_type": account_type,
                "reconcile": account_type in ("asset_receivable", "liability_payable"),
                "active": False,
                "company_ids": [(6, 0, [company_id])],
                "parent_id": parent["account"].id if parent else False,
            }
        )
        openupgrade.logged_query(
            env.cr,
            """
            UPDATE account_account aa SET name = ag.name
            FROM account_group ag WHERE ag.id = %s AND aa.id = %s
            """,
            (group["id"], group["account"].id),
        )
    for group in groups:
        for account in by_group.get(group["id"], []):
            # An account shared by companies has one parent, so not one per company
            if len(account.sudo().company_ids.root_id) == 1:
                account.parent_id = group["account"]
            else:
                _logger.warning(
                    "Account %s is shared by companies, its group %s is not kept",
                    account.id,
                    group["id"],
                )
    Account.invalidate_model(["name"])


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.load_data(env, "account", "20.0.1.6/noupdate_changes.xml")
    _res_company_category_defaults(env)
    _account_journal_group(env)
    _account_group(env)
