# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_xmlids = [
    (
        "stock_account.action_report_stock_valuation",
        "account.action_report_stock_valuation",
    ),
    (
        "stock_account.ir_cron_post_stock_valuation",
        "account.ir_cron_post_stock_valuation",
    ),
]


def _account_payment_state(cr):
    """
    "In process" is called paid now, and what was paid (matched with the bank, or on an
    account that needs no matching) is reconciled
    """
    openupgrade.copy_columns(cr, {"account_payment": [("state", None, None)]})
    openupgrade.logged_query(
        cr,
        """
        UPDATE account_payment
        SET state = CASE state WHEN 'paid' THEN 'reconciled' ELSE 'paid' END
        WHERE state IN ('paid', 'in_process')
        """,
    )


def _account_move_review_state(cr):
    openupgrade.logged_query(
        cr, "ALTER TABLE account_move ADD COLUMN IF NOT EXISTS review_state varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE account_move SET review_state = CASE
            WHEN checked THEN 'reviewed'
            WHEN state = 'posted' THEN 'todo'
            ELSE 'no_review' END
        """,
    )


def _account_move_document_tax_mode(cr):
    """
    Whether prices include taxes was the default of the company, for every tax without
    its own setting. It is a choice per document now, with that same default
    """
    openupgrade.logged_query(
        cr,
        "ALTER TABLE account_move ADD COLUMN IF NOT EXISTS document_tax_mode varchar",
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE account_move am
        SET document_tax_mode = COALESCE(rc.account_price_include, 'tax_excluded')
        FROM res_company rc
        WHERE rc.id = am.company_id AND am.move_type <> 'entry'
        """,
    )


def _account_move_line_deductible_percentage(cr):
    """A fraction of 1 instead of 100"""
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE account_move_line
        ADD COLUMN IF NOT EXISTS deductible_percentage float8 DEFAULT 1.0
        """,
    )
    openupgrade.logged_query(
        cr,
        "ALTER TABLE account_move_line ALTER COLUMN deductible_percentage DROP DEFAULT",
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE account_move_line SET deductible_percentage = deductible_amount / 100.0
        WHERE deductible_amount <> 100
        """,
    )


def _account_report(cr):
    """
    Whether a report is active may differ by company now, over a value for all.
    `foldable` had two values, its successor has three: the third is the ORM's default
    for a line it cannot fold
    """
    openupgrade.logged_query(
        cr, "ALTER TABLE account_report ADD COLUMN IF NOT EXISTS active_fallback bool"
    )
    openupgrade.logged_query(
        cr, "UPDATE account_report SET active_fallback = COALESCE(active, FALSE)"
    )


def _account_journal_group_name(cr):
    """
    Ledger groups are shared by all companies now, so their name must be unique over
    all of them: add the company to the ones that are not
    """
    openupgrade.logged_query(
        cr,
        """
        UPDATE account_journal_group ajg
        SET name = (
            SELECT jsonb_object_agg(t.key, t.value || ' (' || rc.name || ')')
            FROM jsonb_each_text(ajg.name) t
        )
        FROM res_company rc
        WHERE rc.id = ajg.company_id AND EXISTS (
            SELECT 1 FROM account_journal_group other
            WHERE other.name = ajg.name AND other.id <> ajg.id
        )
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_xmlids(env.cr, _renamed_xmlids)
    _account_payment_state(env.cr)
    _account_move_review_state(env.cr)
    _account_move_document_tax_mode(env.cr)
    _account_move_line_deductible_percentage(env.cr)
    _account_report(env.cr)
    _account_journal_group_name(env.cr)
