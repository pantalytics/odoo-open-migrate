# Enterprise in, Community out

Decided 2026-12-23: a backup may be Odoo Enterprise (16 to 19), the result is always Odoo
Community 19. No Enterprise code is used at any point, so none is needed: every table is in the
backup, and Community's own code can take away what it does not know.

## The steps

| Step | On | What |
|---|---|---|
| Enterprise to Community | the backup's version | Enterprise's modules off, what only they had set aside |
| Odoo 17 to 18, ... | each version | OpenUpgrade, as for any Community backup. None when the backup is on 19 |
| Community to open apps | 19.0 | The open apps installed, the data put in, the rest exported |

They are steps like the hops: a snapshot before each, a retry, a fix the AI proposes.

**What is Enterprise** the database says itself: `ir_module_module` with license `OEEL-1` and Odoo
as author (`backup_dump.enterprise`). A vendor's module is an app like any other; when it depends on
an Enterprise module it needs code that does not, or is left out.

## Taking Enterprise off

`community/strip.sql`, one transaction, in this order because each step needs the one before:

1. **Who owns what.** A model or field goes when an Enterprise module has its xml id and no module
   that stays has one. Custom fields (Studio, `x_`) stay, except those that point to something that
   goes.
2. **Selection values** only Enterprise knows, on Community's own records: the value is noted and
   the record gets none, or the first value where one is required.
3. **Views** of Enterprise, on Enterprise's views, of its models, and of its kinds (gantt, map, ...).
   The customer's own among them are kept for the export.
4. **Chatter, files, ratings** on records that go get the model name `oom:<old>`, so deleting the
   model leaves them alone. Activities, email aliases, mail templates with the
   list of their files, and who had which of Enterprise's rights are set aside whole.
5. **Tables** move to the schema `oom_enterprise` as `e_<table>`; columns on Community's tables are
   copied there and dropped. No foreign key crosses.
6. **Odoo's own books**: models, fields, constraints, xml ids, the module's state.

Then `community/strip_records.py`, in `odoo shell`: menus, actions, rights, templates and crons of
those modules, through Odoo's own `unlink`. A record of any other kind stays and is the customer's.

## Putting it in the open apps

`data/enterprise.json` says per Enterprise module which open app takes over: `replaced`, `partly`,
`lost` (exported only) or `not_needed`. `community/repos.json` pins every repository and Python
package. Only the modules needed are put on the addons path. Each script in `community/loads/` reads
the rows set aside (`kept.py`) and makes the open app's records, with their dates, numbers, chatter
and files. Running one twice changes nothing. A script that needs methods or fields of an open app
says so at its start and stops there when the pinned commit has not got them
(`open_app_does_not_fit` in the log), before anything is written: pin a commit that has them.

## What stays behind

`community/settle.py` writes one zip, a separate download: a CSV per table with the names of what a
row points to, the files, the messages, and the customer's own views that no longer fit. A view that
fits for the most part is kept without the parts that do not. A file that Documents shows stays, also
when the record it was attached to does not come along: it becomes the file's own content. Then the schema is dropped: nothing of
this is in the result.

## Checked

The quality checks run as always; the trial balance and open items must be equal to the cent.
Messages and files on a model that only one side has are not counted in checks 1 and 5: what came
along is in `report.community.tables`.

`python scripts/try_enterprise.py 19.0` runs it on stand-in modules
(`tests/fixtures/enterprise_stub`). That taking Enterprise off without its code works on a filled
Enterprise 19.0 demo with 151 of its modules was measured before this was built, with a simpler
script ([spike](spikes/enterprise_to_community.md)). Not measured yet: these steps on a real
Enterprise database.

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
