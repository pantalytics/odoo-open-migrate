# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

# pylint: disable=odoo-addons-relative-import
from odoo import SUPERUSER_ID
from odoo.addons.openupgrade_scripts.apriori import merged_modules, renamed_modules
from openupgradelib import openupgrade

_renamed_xmlids = [
    ("website.default_website", "base.default_website"),
    ("base.state_in_or", "base.state_in_od"),
    ("l10n_in.state_in_la", "base.state_in_la"),
    ("l10n_bh.state_bh_1", "base.state_bh_13"),
    ("l10n_bh.state_bh_3", "base.state_bh_15"),
    ("l10n_bh.state_bh_4", "base.state_bh_17"),
    ("l10n_bh.state_bh_5", "base.state_bh_14"),
    ("l10n_om.state_om_01", "base.state_om_mu"),
    ("l10n_om.state_om_02", "base.state_om_bu"),
    ("l10n_om.state_om_03", "base.state_om_bs"),
    ("l10n_om.state_om_04", "base.state_om_bj"),
    ("l10n_om.state_om_05", "base.state_om_ma"),
    ("l10n_om.state_om_06", "base.state_om_za"),
    ("l10n_om.state_om_07", "base.state_om_da"),
    ("l10n_om.state_om_08", "base.state_om_ss"),
    ("l10n_om.state_om_09", "base.state_om_sj"),
    ("l10n_om.state_om_10", "base.state_om_wu"),
    ("l10n_om.state_om_11", "base.state_om_zu"),
    ("l10n_lb_account.state_lb_01", "base.state_lb_ak"),
    ("l10n_lb_account.state_lb_03", "base.state_lb_bh"),
    ("l10n_lb_account.state_lb_05", "base.state_lb_ba"),
    ("l10n_lb_account.state_lb_07", "base.state_lb_bi"),
    ("l10n_lb_account.state_lb_09", "base.state_lb_jl"),
    ("l10n_lb_account.state_lb_11", "base.state_lb_as"),
    ("l10n_lb_account.state_lb_13", "base.state_lb_na"),
    ("l10n_lb_account.state_lb_15", "base.state_lb_ja"),
]

# Two states became one, or the same state existed once per language
_merged_xmlids = [
    ("base.state_in_dd", "base.state_in_dn"),
    ("l10n_lb_account.state_lb_02_ar", "base.state_lb_ak"),
    ("l10n_lb_account.state_lb_04_ar", "base.state_lb_bh"),
    ("l10n_lb_account.state_lb_06_ar", "base.state_lb_ba"),
    ("l10n_lb_account.state_lb_08_ar", "base.state_lb_bi"),
    ("l10n_lb_account.state_lb_10_ar", "base.state_lb_jl"),
    ("l10n_lb_account.state_lb_12_ar", "base.state_lb_as"),
    ("l10n_lb_account.state_lb_14_ar", "base.state_lb_na"),
    ("l10n_lb_account.state_lb_16_ar", "base.state_lb_ja"),
]

_renamed_fields = [
    ("res.partner.bank", "res_partner_bank", "acc_number", "account_number"),
    (
        "res.partner.bank",
        "res_partner_bank",
        "sanitized_acc_number",
        "sanitized_account_number",
    ),
    ("res.partner.bank", "res_partner_bank", "acc_holder_name", "holder_name"),
]


def _keep_access_rights(cr):
    """
    ir.model.access and ir.rule are merged into ir.access. The modules bring their own
    ir.access records; what a user made is converted in the end script, which needs to
    know which records those were: their xmlids are gone by then. A rule of a module that
    a user changed is the user's own too.
    """
    for table, model in (
        ("ir_model_access", "ir.model.access"),
        ("ir_rule", "ir.rule"),
    ):
        # A module sets the group of a rule as a relation: keep it, as groups may go
        groups = (
            """ARRAY(
                SELECT rel.group_id FROM rule_group_rel rel
                WHERE rel.rule_group_id = t.id ORDER BY rel.group_id
            )"""
            if table == "ir_rule"
            else "CASE WHEN t.group_id IS NULL THEN '{}' ELSE ARRAY[t.group_id] END"
        )
        xmlid = f"""(
            SELECT MIN(d.module || '.' || d.name) FROM ir_model_data d
            JOIN ir_module_module m ON m.name = d.module
            WHERE d.model = '{model}' AND d.res_id = t.id
        )"""
        changed = f"t.write_uid <> {SUPERUSER_ID}" if table == "ir_rule" else "FALSE"
        openupgrade.logged_query(
            cr,
            f"""
            CREATE TABLE {openupgrade.get_legacy_name(table)} AS (
                SELECT t.*, {groups} AS legacy_group_ids, {xmlid} AS legacy_xmlid,
                    {xmlid} IS NULL OR {changed} AS legacy_custom
                FROM {table} t
            )
            """,
        )
    # The new ir.access records have the same xmlids
    openupgrade.logged_query(
        cr,
        "DELETE FROM ir_model_data WHERE model IN ('ir.model.access', 'ir.rule')",
    )


def _ir_model_fields_relation_model_field(cr):
    """New column, which openupgradelib reads when it merges records in 20.0"""
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE ir_model_fields
        ADD COLUMN IF NOT EXISTS relation_model_field varchar
        """,
    )


def _res_partner_bank(cr):
    """
    res.bank is merged into res.partner.bank: every account carries the name, the BIC
    and the address of its bank. What the account has no field for goes in its notes.
    """
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE res_partner_bank
            ADD COLUMN IF NOT EXISTS bank_name varchar,
            ADD COLUMN IF NOT EXISTS bank_bic varchar,
            ADD COLUMN IF NOT EXISTS street varchar,
            ADD COLUMN IF NOT EXISTS street2 varchar,
            ADD COLUMN IF NOT EXISTS zip varchar,
            ADD COLUMN IF NOT EXISTS city varchar,
            ADD COLUMN IF NOT EXISTS state_id int4,
            ADD COLUMN IF NOT EXISTS country_id int4,
            ADD COLUMN IF NOT EXISTS note text
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_partner_bank rpb
        SET bank_name = rb.name,
            bank_bic = UPPER(rb.bic),
            street = rb.street,
            street2 = rb.street2,
            zip = rb.zip,
            city = rb.city,
            state_id = rb.state,
            country_id = rb.country,
            note = NULLIF(CONCAT_WS(E'\n', NULLIF(rpb.note, ''),
                'Bank phone: ' || NULLIF(rb.phone, ''),
                'Bank email: ' || NULLIF(rb.email, '')), '')
        FROM res_bank rb
        WHERE rb.id = rpb.bank_id
        """,
    )


def _ir_model_fields_index(cr):
    """Boolean before, a selection of the kind of index now"""
    openupgrade.copy_columns(cr, {"ir_model_fields": [("index", None, None)]})
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE ir_model_fields
        ALTER COLUMN index TYPE varchar USING CASE WHEN index THEN 'btree' END
        """,
    )


def _ir_act_client_params_store(cr):
    """
    Binary before, text now, with the same content. Odoo's own column conversion would
    write the bytes as hexadecimal
    """
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE ir_act_client
        ALTER COLUMN params_store TYPE text USING convert_from(params_store, 'UTF8')
        """,
    )


def _res_country_zip_applicability(cr):
    openupgrade.logged_query(
        cr, "ALTER TABLE res_country ADD COLUMN IF NOT EXISTS zip_applicability varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_country SET zip_applicability =
            CASE WHEN zip_required IS FALSE THEN 'optional' ELSE 'required' END
        """,
    )


def _res_company_font(cr):
    openupgrade.logged_query(
        cr, "UPDATE res_company SET font = 'Noto_Sans_Mono' WHERE font = 'Fira_Mono'"
    )


def _res_device_log(cr):
    """
    One user agent instead of platform and browser, and the columns are required.
    The user is an integer now, of a user that may be gone
    """
    openupgrade.logged_query(
        cr,
        """
        DELETE FROM res_device_log
        WHERE user_id IS NULL OR session_identifier IS NULL
        """,
    )
    openupgrade.logged_query(
        cr, "ALTER TABLE res_device_log ADD COLUMN IF NOT EXISTS user_agent varchar"
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE res_device_log SET
            user_agent = COALESCE(NULLIF(CONCAT_WS(' ', platform, browser), ''), '-'),
            ip_address = COALESCE(ip_address, '-'),
            first_activity = COALESCE(first_activity, create_date, now() at time zone 'UTC'),
            last_activity = COALESCE(last_activity, write_date, now() at time zone 'UTC')
        """,
    )


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.logged_query(
        env.cr,
        f"""
        CREATE TABLE {openupgrade.get_legacy_name("ir_module_module")}
        AS (SELECT name, state FROM ir_module_module)
        """,
    )
    _keep_access_rights(env.cr)
    _ir_model_fields_relation_model_field(env.cr)
    openupgrade.update_module_names(env.cr, renamed_modules.items(), environment_namespec=True)
    openupgrade.update_module_names(
        env.cr, merged_modules.items(), merge_modules=True, environment_namespec=True
    )
    openupgrade.clean_transient_models(env.cr)
    openupgrade.rename_xmlids(env.cr, _renamed_xmlids)
    openupgrade.rename_xmlids(env.cr, _merged_xmlids, allow_merge=True)
    openupgrade.rename_fields(env, _renamed_fields)
    _res_partner_bank(env.cr)
    _ir_model_fields_index(env.cr)
    _ir_act_client_params_store(env.cr)
    _res_country_zip_applicability(env.cr)
    _res_company_font(env.cr)
    _res_device_log(env.cr)
