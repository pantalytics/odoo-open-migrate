"""Runs inside Odoo 17.0 to 19.0, as a server wide module (runner/keep.py), never installed.

After an update Odoo deletes every record with a module's xml id that the module no longer
ships (`ir.model.data._process_end`), whoever changed or uses it. Demo contacts, a product or a
stage are among them, and people make those their own (docs/spikes/shipped_records.md). Here a
record stays when in doubt: it only loses its xml id, so it is the customer's from then on.
Screens, rights and other parts of the program itself still go, and set-up nobody changed or uses.
"""

import logging

from odoo.addons.base.models.ir_model import IrModelData

_logger = logging.getLogger(__name__)
_delete = IrModelData._process_end_unlink_record

# The two lists are in runner/fixes.py too, for an app that is left out.
# Parts of the program, not of the customer's business: they go when the module drops them.
PROGRAM = (
    "ir.",
    "res.groups",
    "mail.message.subtype",
    "digest.tip",
    "onboarding.",
    "report.",
    "theme.",
    "web_tour.",
    "website.configurator",
    "website.snippet",
    "account.report",
    "account.account.tag",
)
# Set-up: it goes when nobody changed it and nothing that stays refers to it. Who changed any
# other record last proves nothing: a scheduled action or the portal writes Odoo's own user over
# the person's name. So every other record stays.
SETUP = {
    "ir.exports",
    "ir.exports.line",
    "ir.filters",
    "mail.activity.type",
    "mail.template",
    "payment.method",
    "payment.provider",
    "res.country.state",
    "sms.template",
    "spreadsheet.dashboard",
    "website.menu",
    "website.page",
}
# Named like the program and yet used by records: a number series, a file in a text or a page.
RECORDS = {"ir.attachment", "ir.sequence"}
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
# Rows on any record, by model and id: these count when a person made them, or a mail came in.
BY_HAND = {
    "mail_message": "(t.create_uid > 1 OR t.message_type = 'email')",
    "ir_attachment": "t.create_uid > 1",
    "mail_activity": "t.create_uid > 1",
}
NOT_SHIPPED = (
    "NOT EXISTS (SELECT 1 FROM ir_model_data d JOIN ir_module_module m ON m.name = d.module "
    "WHERE d.model = %(row)s AND d.res_id = {row})"
)


def _program(model):
    return model.startswith(PROGRAM) and model not in SETUP | RECORDS


def _counts(model, row):
    """SQL: whether a row of `model` that refers to a record makes that record used. One of a
    kind that stays always does; other rows when no module shipped them. Of a table without a
    model nobody knows, so it does."""
    if model is None or not (_program(model) or model in SETUP):
        return "true"
    return NOT_SHIPPED.format(row=row)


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


def _pointers(env):
    """(table, model, condition) for each column that refers to a record without a foreign key.
    The condition has room for the model and the id."""
    env.cr.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = 'public'"
    )
    columns = {(table, column): kind for table, column, kind in env.cr.fetchall()}
    out = []
    for name in env:
        model = env[name]
        table = model._table
        if model._abstract or not model._auto or table in ASIDE - BY_HAND.keys():
            continue
        also = f" AND {BY_HAND[table]}" if table in BY_HAND else ""
        for field in model._fields.values():
            kind = columns.get((table, field.name))
            column = f't."{field.name}"'
            where = None
            if kind is None:
                continue
            if field.type == "reference" or (table, field.name) == (
                "ir_property",  # 17.0: a value per company
                "value_reference",
            ):
                where = f"{column} = %(model)s || ',' || %(id)s"
            elif field.type == "many2one_reference" and (table, field.model_field) in columns:
                where = f'{column} = %(id)s AND t."{field.model_field}" = %(model)s'
            elif field.type == "many2one" and kind == "jsonb":  # 18.0: a value per company
                where = (
                    f"%(model)s = '{field.comodel_name}' AND CASE jsonb_typeof({column}) "
                    f"WHEN 'object' THEN EXISTS (SELECT 1 FROM jsonb_each_text({column}) v "
                    "WHERE v.value = %(id)s::text) ELSE false END"
                )
            elif field.type == "properties_definition" and kind == "jsonb":
                # A property people added that takes such records: which ones it does not say.
                where = f"{column} @> jsonb_build_array(jsonb_build_object('comodel', %(model)s))"
            if where:
                out.append((table, name, where + also))
    return out


def _used(env, record):
    """Something refers to the record that makes it used: the table and column, or None."""
    cr, table = env.cr, record._table
    models = {env[m]._table: m for m in env if not env[m]._abstract}
    for name, column, other, has_id in _references(env, table):
        name = name.strip('"')
        if name in ASIDE or column in ("create_uid", "write_uid"):
            continue
        itself = ""
        if has_id:
            model, row = models.get(name), "t.id"
            if name == table:
                itself = f'AND t.id <> t."{column}"'
        else:  # a many2many: the record at its other end counts
            cr.execute(
                "SELECT c.confrelid::regclass::text FROM pg_constraint c JOIN pg_attribute a "
                "ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
                "WHERE c.contype = 'f' AND c.conrelid = %s::regclass AND a.attname = %s",
                (f'"{name}"', other),
            )
            end = (cr.fetchone() or [""])[0].strip('"')
            model, row = models.get(end), f't."{other}"'
        cr.execute(
            f'SELECT 1 FROM "{name}" t WHERE t."{column}" = %(id)s {itself} '
            f"AND {_counts(model, row)} LIMIT 1",
            {"id": record.id, "row": model},
        )
        if cr.fetchone():
            return f"{name}.{column}"
    for name, model, where in _pointers(env):
        cr.execute(
            f'SELECT 1 FROM "{name}" t WHERE {where} AND {_counts(model, "t.id")} LIMIT 1',
            {"model": record._name, "id": record.id, "row": model},
        )
        if cr.fetchone():
            return name
    return None


def _why(env, record):
    """Why a record stays because of what people did with it, or None."""
    # What waits in memory counts as well, and only plain SQL is used: a computed field that
    # breaks must not break the update.
    env.flush_all()
    return "changed" if _changed(env.cr, record._table, record.id) else _used(env, record)


def _keep(env, record, why):
    """The record is the customer's from now on. A file keeps its xml id: pages name it."""
    what = "UPDATE ir_model_data d SET noupdate = true FROM ir_module_module m"
    if record._name != "ir.attachment":
        what = "DELETE FROM ir_model_data d USING ir_module_module m"
    env.cr.execute(
        f"{what} WHERE m.name = d.module AND d.model = %s AND d.res_id = %s",
        (record._name, record.id),
    )
    env.invalidate_all()
    env.registry.clear_cache()
    _logger.info("OOM kept: %s %s, %s", record._name, record.id, why)


def _process_end_unlink_record(self, record):
    model = record._name
    if _program(model) or not record._auto:
        return _delete(self, record)
    why = _why(self.env, record) if model in SETUP else "a record"
    if why:
        return _keep(self.env, record, why)
    _logger.info("OOM not kept: %s %s", model, record.id)
    return _delete(self, record)


IrModelData._process_end_unlink_record = _process_end_unlink_record

try:
    from openupgradelib import openupgrade
except ImportError:  # not a hop: the open apps' own update has no OpenUpgrade
    openupgrade = None


def _stays(env, record):
    """Whether what OpenUpgrade deletes by name stays. The new version has another way for it,
    so only what people changed or use does. The template user goes, unless it is active."""
    model = record._name
    if _program(model) or not record._auto or model == "stock.location":
        return None  # the locations above a warehouse: 19.0 has none, its own are put loose
    if model == "res.users":
        env.cr.execute("SELECT 1 FROM res_users WHERE id = %s AND active", (record.id,))
        return "active" if env.cr.fetchone() else None
    return "a contact" if model == "res.partner" else _why(env, record)


if openupgrade:
    _delete_by_name = openupgrade.delete_records_safely_by_xml_id

    def delete_records_safely_by_xml_id(env, xml_ids, *args, **kwargs):
        go = []
        for name in xml_ids:
            try:
                record = env.ref(name, raise_if_not_found=False)
            except KeyError:  # its model is not loaded yet: OpenUpgrade's own answer to that
                record = None
            why = _stays(env, record) if record else None
            if why:
                _keep(env, record, why)
            else:
                go.append(name)
        return _delete_by_name(env, go, *args, **kwargs)

    openupgrade.delete_records_safely_by_xml_id = delete_records_safely_by_xml_id
