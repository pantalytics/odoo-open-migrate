"""Runs inside Odoo 17.0 to 19.0, as a server wide module (runner/keep.py), never installed.

After an update Odoo deletes every record with a module's xml id that the module no longer
ships (`ir.model.data._process_end`). Demo contacts, a product or a tag from the demo data are
among them, and people make those their own (docs/spikes/shipped_records.md). Here a record
that a person changed, or that something a module did not ship refers to, stays: it only loses
its xml id, so it is the customer's from then on. Screens, menus, rights and other parts of the
program itself still go.
"""

import logging

from odoo.addons.base.models.ir_model import IrModelData

_logger = logging.getLogger(__name__)
_delete = IrModelData._process_end_unlink_record

# Parts of the program, not of the customer's business: they go when the module drops them.
PROGRAM = (
    "ir.",
    "res.groups",
    "mail.message.subtype",
    "mail.activity.type",
    "digest.tip",
    "onboarding.",
    "report.",
    "theme.",
    "web_tour.",
    "website.configurator",
    "website.snippet",
    "spreadsheet.dashboard",
    "account.report",
    "account.account.tag",
)
# A row here does not make a record used: Odoo writes them beside every record.
ASIDE = {
    "mail_followers",
    "mail_message",
    "mail_mail",
    "mail_notification",
    "mail_tracking_value",
    "res_users_settings",
    "res_users_log",
    "ir_model_data",
}


def _changed(cr, table, res_id):
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
        "AND table_name = %s AND column_name = 'write_uid'",
        (table,),
    )
    if not cr.fetchone():
        return False
    cr.execute(f'SELECT write_uid > 1 OR create_uid > 1 FROM "{table}" WHERE id = %s', (res_id,))
    return bool((cr.fetchone() or [False])[0])


def _references(env, table):
    """(table, column, model or None, other column) for each foreign key to `table`."""
    cr = env.cr
    cr.execute(
        "SELECT c.conrelid::regclass::text, a.attname, (SELECT min(o.attname) FROM pg_attribute o "
        "WHERE o.attrelid = c.conrelid AND o.attnum > 0 AND NOT o.attisdropped "
        "AND o.attname <> a.attname), EXISTS (SELECT 1 FROM pg_attribute i WHERE "
        "i.attrelid = c.conrelid AND i.attname = 'id') FROM pg_constraint c JOIN pg_attribute a "
        "ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] WHERE c.contype = 'f' "
        "AND c.confrelid = %s::regclass AND cardinality(c.conkey) = 1",
        (f'"{table}"',),
    )
    return cr.fetchall()


def _used(env, record):
    """Something no module ships refers to the record: the table and column, or None."""
    cr, table = env.cr, record._table
    models = {env[m]._table: m for m in env if not env[m]._abstract}
    for name, column, other, has_id in _references(env, table):
        name = name.strip('"')
        if name in ASIDE or column in ("create_uid", "write_uid"):
            continue
        if has_id:
            model, row, itself = models.get(name), "t.id", ""
            if name == table:
                itself = "AND t.id <> t." + f'"{column}"'
        else:  # a many2many: the record at its other end counts
            cr.execute(
                "SELECT c.confrelid::regclass::text FROM pg_constraint c JOIN pg_attribute a "
                "ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
                "WHERE c.contype = 'f' AND c.conrelid = %s::regclass AND a.attname = %s",
                (f'"{name}"', other),
            )
            end = (cr.fetchone() or [""])[0].strip('"')
            model, row, itself = models.get(end), f't."{other}"', ""
        if model is None:
            continue
        cr.execute(
            f'SELECT 1 FROM "{name}" t WHERE t."{column}" = %s {itself} AND NOT EXISTS '
            "(SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
            f"WHERE d.model = %s AND d.res_id = {row}) LIMIT 1",
            (record.id, model),
        )
        if cr.fetchone():
            return f"{name}.{column}"
    return None


def _process_end_unlink_record(self, record):
    model = record._name
    if model.startswith(PROGRAM) or not record._auto:
        return _delete(self, record)
    # What waits in memory counts as well, and only plain SQL is used: a computed field that
    # breaks must not break the update.
    self.env.flush_all()
    changed = _changed(self.env.cr, record._table, record.id)
    where = None if changed else _used(self.env, record)
    if not changed and not where:
        _logger.info("OOM not kept: %s %s", model, record.id)
        return _delete(self, record)
    self.env.cr.execute(
        "DELETE FROM ir_model_data d USING ir_module_module m WHERE m.name = d.module "
        "AND d.model = %s AND d.res_id = %s",
        (model, record.id),
    )
    self.env.invalidate_all()
    self.env.registry.clear_cache()
    _logger.info("OOM kept: %s %s, %s", model, record.id, "changed" if changed else where)


IrModelData._process_end_unlink_record = _process_end_unlink_record
