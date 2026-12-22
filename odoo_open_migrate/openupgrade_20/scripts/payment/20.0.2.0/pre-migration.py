# Copyright 2026 Pantalytics B.V.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

_logger = logging.getLogger(__name__)


def _payment_provider_state(cr):
    """
    Enabled is live, test is not live, and disabled is archived. A provider whose module
    is not installed is only an offer to install it: that one stays.
    """
    openupgrade.logged_query(
        cr,
        """
        ALTER TABLE payment_provider
            ADD COLUMN IF NOT EXISTS is_live bool,
            ADD COLUMN IF NOT EXISTS active bool
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        UPDATE payment_provider
        SET is_live = (state = 'enabled'),
            active = (state <> 'disabled' OR code = 'none')
        """,
    )


def _copy_payment_method(cr, method_id):
    """A copy of the method with its image, countries and currencies"""
    cr.execute(
        """
        SELECT string_agg(quote_ident(column_name), ', ')
        FROM information_schema.columns
        WHERE table_name = 'payment_method' AND table_schema = current_schema()
            AND column_name <> 'id'
        """
    )
    columns = cr.fetchone()[0]
    cr.execute(
        f"""
        INSERT INTO payment_method ({columns})
        SELECT {columns} FROM payment_method WHERE id = %s RETURNING id
        """,
        (method_id,),
    )
    copy_id = cr.fetchone()[0]
    for table in ("payment_method_res_country_rel", "payment_method_res_currency_rel"):
        column = table.replace("payment_method_", "").replace("_rel", "_id")
        cr.execute(
            f"""
            INSERT INTO {table} (payment_method_id, {column})
            SELECT %s, {column} FROM {table} WHERE payment_method_id = %s
            """,
            (copy_id, method_id),
        )
    cr.execute(
        """
        INSERT INTO ir_attachment (
            name, type, res_model, res_field, res_id, store_fname, db_datas, checksum,
            file_size, mimetype, company_id, create_uid, create_date, write_uid,
            write_date
        )
        SELECT name, type, res_model, res_field, %s, store_fname, db_datas, checksum,
            file_size, mimetype, company_id, create_uid, create_date, write_uid,
            write_date
        FROM ir_attachment WHERE res_model = 'payment.method' AND res_id = %s
            AND res_field IS NOT NULL
        """,
        (copy_id, method_id),
    )
    return copy_id


def _payment_method_provider(cr):
    """
    Providers shared their payment methods, now each has its own. Every provider in use
    gets a copy of each of its methods, and its transactions and tokens refer to that.
    The module of the provider finds its methods by xmlid, so they keep their settings.
    Methods of providers that are not installed go: installing one makes them again.
    """
    legacy = openupgrade.get_legacy_name("payment_method")
    openupgrade.logged_query(cr, f"CREATE TABLE {legacy} AS (SELECT * FROM payment_method)")
    openupgrade.logged_query(
        cr, "ALTER TABLE payment_method ADD COLUMN IF NOT EXISTS provider_id int4"
    )
    cr.execute(
        """
        SELECT p.provider_id, p.method_id, pp.code, (
            SELECT MIN(d.name) FROM ir_model_data d
            WHERE d.model = 'payment.method' AND d.res_id = p.method_id
                AND d.module IN ('payment', 'payment_' || pp.code)
        )
        FROM (
            SELECT payment_provider_id AS provider_id, payment_method_id AS method_id
            FROM payment_method_payment_provider_rel
            JOIN payment_provider ON id = payment_provider_id AND code <> 'none'
            UNION SELECT provider_id, payment_method_id FROM payment_transaction
            UNION SELECT provider_id, payment_method_id FROM payment_token
        ) p
        JOIN payment_provider pp ON pp.id = p.provider_id
        WHERE p.method_id IS NOT NULL
        ORDER BY EXISTS (
            SELECT 1 FROM ir_model_data d
            WHERE d.model = 'payment.provider' AND d.res_id = p.provider_id
        ) DESC, p.provider_id, p.method_id
        """
    )
    copies, named = {}, set()
    for provider_id, method_id, code, xmlid_name in cr.fetchall():
        copy_id = copies[provider_id, method_id] = _copy_payment_method(cr, method_id)
        cr.execute(
            "UPDATE payment_method SET provider_id = %s WHERE id = %s",
            (provider_id, copy_id),
        )
        for table in ("payment_transaction", "payment_token"):
            cr.execute(
                f"""
                UPDATE {table} SET payment_method_id = %s
                WHERE provider_id = %s AND payment_method_id = %s
                """,
                (copy_id, provider_id, method_id),
            )
        if xmlid_name and code != "none" and (code, xmlid_name) not in named:
            # For the provider of the module; its copies in other companies have none
            named.add((code, xmlid_name))
            cr.execute(
                """
                INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
                VALUES (%s, %s, 'payment.method', %s, TRUE)
                ON CONFLICT (module, name) DO UPDATE SET res_id = EXCLUDED.res_id
                """,
                (f"payment_{code}", xmlid_name, copy_id),
            )
    for (provider_id, _method_id), copy_id in copies.items():
        cr.execute(
            "SELECT primary_payment_method_id FROM payment_method WHERE id = %s",
            (copy_id,),
        )
        primary_id = cr.fetchone()[0]
        if primary_id:
            cr.execute(
                "UPDATE payment_method SET primary_payment_method_id = %s WHERE id = %s",
                (copies.get((provider_id, primary_id)), copy_id),
            )
    cr.execute(
        """
        SELECT id, code FROM payment_method pm WHERE provider_id IS NULL
            AND NOT EXISTS (
                SELECT 1 FROM ir_model_data d
                WHERE d.model = 'payment.method' AND d.res_id = pm.id
            )
            AND NOT EXISTS (
                SELECT 1 FROM payment_method_payment_provider_rel rel
                JOIN payment_provider pp ON pp.id = rel.payment_provider_id
                WHERE rel.payment_method_id = pm.id AND pp.code <> 'none'
            )
        """
    )
    for method_id, code in cr.fetchall():
        _logger.warning(
            "Payment method %s (%s) was made by a user and has no provider that is "
            "installed, it is not kept",
            method_id,
            code,
        )
    openupgrade.logged_query(
        cr,
        """
        DELETE FROM ir_attachment WHERE res_model = 'payment.method' AND res_id IN (
            SELECT id FROM payment_method WHERE provider_id IS NULL
        )
        """,
    )
    openupgrade.logged_query(
        cr,
        """
        DELETE FROM ir_model_data WHERE model = 'payment.method' AND res_id IN (
            SELECT id FROM payment_method WHERE provider_id IS NULL
        )
        """,
    )
    openupgrade.logged_query(cr, "DELETE FROM payment_method WHERE provider_id IS NULL")


@openupgrade.migrate()
def migrate(env, version):
    openupgrade.rename_xmlids(
        env.cr,
        [("payment.cron_post_process_payment_tx", "payment.post_processing_cron")],
    )
    _payment_provider_state(env.cr)
    _payment_method_provider(env.cr)
