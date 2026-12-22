# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade

_renamed_fields = [
    ("product.template", "product_template", "expense_policy", "reinvoice_policy"),
]


def _sale_order(cr):
    """
    Taxes included or not is a choice per order, with the default it had for the whole
    company. No online payment is a prepayment of 0% now.
    """
    openupgrade.logged_query(
        cr, "ALTER TABLE sale_order ADD COLUMN IF NOT EXISTS document_tax_mode varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE sale_order so
        SET document_tax_mode = COALESCE(rc.account_price_include, 'tax_excluded')
        FROM res_company rc WHERE rc.id = so.company_id
        """,
    )
    openupgrade.copy_columns(cr, {"sale_order": [("prepayment_percent", None, None)]})
    openupgrade.logged_query(
        cr,
        """
        UPDATE sale_order SET prepayment_percent = 0
        WHERE require_payment IS NOT TRUE AND prepayment_percent <> 0
        """,
    )


def _sale_order_line_customer_lead(cr):
    """Whole days; the ORM would leave the old column and start an empty one"""
    openupgrade.copy_columns(cr, {"sale_order_line": [("customer_lead", None, None)]})
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE sale_order_line
        ALTER COLUMN customer_lead TYPE int4 USING CEIL(customer_lead)::int4
        """,
    )


def _invoice_policy(cr):
    """Required now. The default of new products moved from a setting to the company"""
    openupgrade.logged_query(
        cr,
        "UPDATE product_template SET invoice_policy = 'order' WHERE invoice_policy IS NULL",
    )
    openupgrade.logged_query(
        cr, "ALTER TABLE res_company ADD COLUMN IF NOT EXISTS sale_invoice_policy varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_company rc SET sale_invoice_policy = COALESCE((
            SELECT d.json_value::jsonb #>> '{}' FROM ir_default d
            JOIN ir_model_fields f ON f.id = d.field_id
            WHERE f.model = 'product.template' AND f.name = 'invoice_policy'
                AND d.user_id IS NULL AND d.condition IS NULL
                AND (d.company_id IS NULL OR d.company_id = rc.id)
            ORDER BY d.company_id NULLS LAST LIMIT 1
        ), 'order')
        """,
    )


def _product_template_sale_delay(cr):
    """
    From stock, and by company now. A product of one company is only used in there, but
    writing the value for all of them does no harm
    """
    if not openupgrade.column_exists(cr, "product_template", "sale_delay"):
        return
    legacy = openupgrade.get_legacy_name("sale_delay")
    openupgrade.rename_columns(cr, {"product_template": [("sale_delay", legacy)]})
    openupgrade.logged_query(cr, "ALTER TABLE product_template ADD COLUMN sale_delay jsonb")
    openupgrade.logged_query(
        cr,
        f"""
        UPDATE product_template SET sale_delay = (
            SELECT jsonb_object_agg(rc.id::text, {legacy}) FROM res_company rc
        )
        WHERE {legacy} <> 0
        """,
    )


def _action_accrued_revenue(cr):
    """This action is a server action now, under the same xmlid"""
    openupgrade.logged_query(
        cr,
        """
        WITH data AS (
            DELETE FROM ir_model_data
            WHERE module = 'sale' AND model = 'ir.actions.act_window'
                AND name = 'action_accrued_revenue_entry_sale_order_line'
            RETURNING res_id
        )
        DELETE FROM ir_act_window WHERE id IN (SELECT res_id FROM data)
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_fields(env, _renamed_fields)
    _action_accrued_revenue(env.cr)
    _sale_order(env.cr)
    _sale_order_line_customer_lead(env.cr)
    _invoice_policy(env.cr)
    _product_template_sale_delay(env.cr)
