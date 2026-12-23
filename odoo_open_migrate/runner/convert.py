"""The hop that makes an Enterprise database Community, on the version it is on.

Mixed into `DockerRunner`; the pipeline asks for it as the hop "19.0 to 19.0".
There is no Enterprise code here, so Odoo cannot simply uninstall its modules.
Measured in docs/spikes/enterprise_to_community.md, in one `odoo shell` on
Odoo's own Community image, in one transaction:

1. the xml ids of records that stay are forgotten (`enterprise.goes` says which
   go), or the uninstall would delete orders and products a module once loaded;
2. the tables of the models only these modules have are dropped: Odoo's
   uninstall drops a table only for a model it has the code of, and a table left
   behind holds on by foreign key to records that have to go;
3. Odoo's own `module_uninstall` removes the rest: fields, columns, views, menus.

Then Odoo loads every module that is left with `--update=all`, with the new code
of the customer's own apps. An app the person left out goes in the same step.
"""

from pathlib import Path

from .. import enterprise
from . import fixes

SCRIPT = """\
gone = {names}
cr = env.cr
modules = env['ir.module.module'].search([('name', 'in', gone)])
absent = sorted(set(gone) - set(modules.mapped('name')))
if absent:
    raise Exception('not in this database: ' + ', '.join(absent))
cr.execute('''
    SELECT m.model FROM ir_model m
     WHERE m.state = 'base'
       AND EXISTS (SELECT 1 FROM ir_model_data d
                    WHERE d.model = 'ir.model' AND d.res_id = m.id AND d.module = ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM ir_model_data d
                    WHERE d.model = 'ir.model' AND d.res_id = m.id AND NOT d.module = ANY(%s))
''', [gone, gone])
dead = [row[0] for row in cr.fetchall()]
cr.execute('''DELETE FROM ir_model_data WHERE module = ANY(%s) AND NOT {goes}''', [gone])
kept = cr.rowcount
dropped = 0
for model in dead:
    table = model.replace('.', '_')
    cr.execute('''SELECT relkind FROM pg_class
                   WHERE relname = %s AND relnamespace = 'public'::regnamespace
                     AND relkind IN ('r', 'v')''', [table])
    row = cr.fetchone()
    if row:
        kind = 'VIEW' if row[0] == 'v' else 'TABLE'
        cr.execute('DROP ' + kind + ' "' + table.replace('"', '""') + '" CASCADE')
        dropped += 1
modules.module_uninstall()
cr.commit()
print('oom: modules out', len(gone), 'tables dropped', dropped, 'records kept', kept)
"""


def script(leaving: list[str]) -> str:
    names = sorted({fixes.module_name(m) for m in leaving})
    # `%` is the driver's own sign inside a statement with parameters.
    return SCRIPT.format(names=names, goes=enterprise.goes_sql("model").replace("%", "%%"))


def still_there_sql(leaving: list[str]) -> str:
    names = ", ".join(f"'{fixes.module_name(m)}'" for m in sorted(set(leaving)))
    return (
        f"SELECT count(*) FROM ir_module_module WHERE name IN ({names}) AND state <> 'uninstalled'"
    )


class ConvertSteps:
    """Uses `DockerBase`'s `odoo`, `db_args` and `owner_psql`."""

    def _take_out(self, job_dir: Path, image: str, core: str, leaving: list[str], fh) -> bool:
        if not leaving:
            return True
        args = ["shell", *self.db_args(job_dir), "--no-http", f"--addons-path={core}"]
        rc = self.odoo(job_dir, image, args, fh, input=script(leaving))
        left = self.owner_psql(
            job_dir, "work", still_there_sql(leaving), reason="docker_failed"
        ).strip()
        fh.write(f"oom: Enterprise's modules out: exit {rc}, still there {left}\n")
        if rc != 0 or left != "0":
            fh.write("ERROR oom: Enterprise's modules could not be taken out\n")
            return False
        return True

    def _load_all(self, job_dir: Path, image: str, paths: str, addons, neutralize, fh) -> bool:
        args = [*self.db_args(job_dir), "--stop-after-init", "--no-http"]
        args += [f"--addons-path={paths}", "--update=all", "--log-level=info"]
        if neutralize:
            args += fixes.NEUTRALIZE_ARGS
        rc = self.odoo(job_dir, image, args, fh, addons=tuple(addons))
        fh.write(f"oom: Odoo loaded as Community, exit {rc}\n")
        return rc == 0
