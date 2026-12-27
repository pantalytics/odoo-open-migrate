"""What the Docker runner sends to the database for a fix, and to keep a run quiet.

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

While the run lasts nothing is sent: every `ir_mail_server`, `ir_cron` and
`fetchmail_server` is off from the restore on (SCHEDULES), and Odoo itself gets
`--smtp=127.0.0.1 --smtp-port=9` (nothing listens there in the container, so a
mail Odoo tries to send fails locally) and `--max-cron-threads=0`, on a network
without a way out. What the results have on or off is packing.py's: the test
copy gets Odoo's own `neutralize`, the other one is as at the customer.
"""

# The names live in recipe.py, which checks them when a fix is proposed.
from ..recipe import MODULE, BadModuleName, module_name  # noqa: F401

# Off from the restore on, in every run (docs/spikes/restore_isolation.md): `ref` is
# switched off before `work` is copied from it, so no Odoo process ever starts on a
# database whose crons or mail servers are on. At the end exactly the rows that were on in
# the backup go back on (`reactivate_sql`), for the result to go live with.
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


# What goes with an app that is left out: parts of the program, and set-up. The same lists as in
# keep/oom_keep. Any other record it brought is the customer's by now and stays; Odoo would delete
# it, changed and used or not. What is in the app's own tables goes with those.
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
SETUP = (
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
)
RECORDS = ("ir.attachment", "ir.sequence")


def uninstall_script(name: str) -> str:
    name = module_name(name)
    return f"""\
env.cr.execute(
    "SELECT id, model FROM ir_model_data WHERE module = %s AND model NOT IN %s", ['{name}', {SETUP}]
)
theirs = [i for i, m in env.cr.fetchall() if m in {RECORDS} or not m.startswith({PROGRAM})]
env.cr.execute("DELETE FROM ir_model_data WHERE id = ANY(%s)", [theirs])
module = env['ir.module.module'].search([('name', '=', '{name}')])
module.button_immediate_uninstall()
env.cr.commit()
print('OOM uninstall done: {name}')
"""
