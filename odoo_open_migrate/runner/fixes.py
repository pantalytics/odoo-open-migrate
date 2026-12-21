"""What the Docker runner sends to the database for a fix, and for neutralizing.

`sql`: the fix's body as written, in one transaction (`psql
--single-transaction`, stop at the first error). Nothing of it is committed
when one statement fails.

`rename` ("old new"): the same updates as openupgradelib's
`update_module_names` without merging (the call OpenUpgrade's own base
migration makes for the renames it knows): the module row, its
`base.module_<name>` xml id, the xml ids of the module's records, and the
dependencies that name it. It refuses when `old` is not in the database, or
when `new` already is: that is a merge, not a rename, and a merge needs a
person to say which of the two wins.

`uninstall` (a module name): Odoo's own uninstall, `button_immediate_uninstall`,
in `odoo shell` on the image of the series the database is on when the fix
runs (the hop's source for a pre fix, its target for a post fix). That runs
the module's uninstall hooks and drops its tables and columns with the code
that made them. Setting `state = 'to remove'` by SQL and letting the hop's
update pick it up would uninstall it on the next version, with code that may
not know the module's tables, so we do not. The runner checks the state
before (installed) and after (uninstalled) by SQL and fails the hop otherwise.

Neutralizing (test runs): before the hop, and again after the post fixes so
that the zip handed back cannot send either, every `ir_mail_server` and
`ir_cron` is set inactive, so is `fetchmail_server` where it exists, and
`database.is_neutralized` is set so Odoo shows its banner. The hop's Odoo
process itself gets `--smtp=127.0.0.1 --smtp-port=9` (nothing listens there
in the container, so a mail Odoo tries to send fails locally) and
`--max-cron-threads=0`. These are the columns and keys Odoo 16 to 19 share;
Odoo's own `neutralize` command would add more per module but runs only on a
database its image can load, which a database between two versions is not.
"""

# The names live in recipe.py, which checks them when a fix is proposed.
from ..recipe import MODULE, BadModuleName, module_name  # noqa: F401

# Off from the restore on, in every run (docs/spikes/restore_isolation.md): `ref` is
# switched off before `work` is copied from it, so no Odoo process ever starts on a
# database whose crons or mail servers are on. A production run switches back on, before
# packing, exactly the rows that were on in the backup (`reactivate_sql`).
SCHEDULES = ("ir_cron", "ir_mail_server", "fetchmail_server")
SCHEDULES_OFF_SQL = """\
UPDATE ir_mail_server SET active = false WHERE active;
UPDATE ir_cron SET active = false WHERE active;
DO $oom$ BEGIN
  IF to_regclass('fetchmail_server') IS NOT NULL THEN
    UPDATE fetchmail_server SET active = false WHERE active;
  END IF;
END $oom$;
"""


def active_sql(tables: list[str]) -> str:
    """`{table: [ids]}` of the rows that are on, as one JSON value, for `tables`."""
    parts = [
        f"'{t}', (SELECT coalesce(json_agg(id ORDER BY id), '[]'::json) FROM {t} WHERE active)"
        for t in tables
        if t in SCHEDULES
    ]
    return f"SELECT json_build_object({', '.join(parts)})"


def reactivate_sql(active: dict, tables: list[str]) -> str:
    """Switch back on the rows of `active` that still exist, in the `tables` there are now."""
    out = []
    for table in SCHEDULES:
        ids = [int(i) for i in active.get(table, []) if isinstance(i, int)]
        if table in tables and ids:
            out.append(
                f"UPDATE {table} SET active = true WHERE id IN ({', '.join(map(str, ids))});"
            )
    return "\n".join(out)


NEUTRALIZE_SQL = (
    SCHEDULES_OFF_SQL
    + """\
INSERT INTO ir_config_parameter (key, value) VALUES ('database.is_neutralized', 'true')
  ON CONFLICT (key) DO UPDATE SET value = 'true';
"""
)

NEUTRALIZE_ARGS = ["--smtp=127.0.0.1", "--smtp-port=9"]


def rename_sql(body: str) -> str:
    old, new = (module_name(part) for part in body.split())
    return f"""\
DO $oom$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM ir_module_module WHERE name = '{old}') THEN
    RAISE EXCEPTION 'rename: module {old} is not in this database';
  END IF;
  IF EXISTS (SELECT 1 FROM ir_module_module WHERE name = '{new}') THEN
    RAISE EXCEPTION 'rename: module {new} is already in this database, a merge is not a rename';
  END IF;
END $oom$;
UPDATE ir_module_module SET name = '{new}' WHERE name = '{old}';
UPDATE ir_model_data SET name = 'module_{new}'
  WHERE name = 'module_{old}' AND module = 'base' AND model = 'ir.module.module';
UPDATE ir_model_data SET module = '{new}'
  WHERE module = '{old}' AND name NOT IN (SELECT name FROM ir_model_data WHERE module = '{new}');
UPDATE ir_model_data SET name = name || '_openupgrade_' || id, module = '{new}', noupdate = false
  WHERE module = '{old}';
UPDATE ir_module_module_dependency SET name = '{new}' WHERE name = '{old}';
"""


def module_state_sql(name: str) -> str:
    name = module_name(name)
    return f"SELECT coalesce((SELECT state FROM ir_module_module WHERE name = '{name}'), 'absent')"


def uninstall_script(name: str) -> str:
    name = module_name(name)
    return f"""\
module = env['ir.module.module'].search([('name', '=', '{name}')])
module.button_immediate_uninstall()
env.cr.commit()
print('OOM uninstall done: {name}')
"""
