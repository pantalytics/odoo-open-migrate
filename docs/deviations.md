# Where we deviate from OpenUpgrade

An upgrade has layers, each with its own source and its own place to change:

| Layer | Where its upgrade comes from | Where we change it |
|---|---|---|
| Odoo's own apps, Community | OCA OpenUpgrade, at a pinned commit | upstream, at OCA. Until the fix is in: a step below |
| Odoo's own apps, Enterprise | Odoo's upgrade service. Not in v1, refused with `enterprise_not_yet` | nowhere, it is Odoo's |
| OCA apps | OCA's release for the target version, from PyPI. Also for a module Odoo dropped and OCA went on with, under OCA's name | upstream, at OCA |
| Vendor and custom apps | the new code the customer points to, with its own migration scripts | by whoever owns the code; or the app is left out |
| Configuration made in Odoo (own fields, views, automations, reports) | comes along in the database | the job's recipe |
| The data | comes along in the database | the job's recipe; compared before and after |

For 19.0 to 20.0, which nobody can pick yet, OpenUpgrade has no migration scripts.
Ours are in `odoo_open_migrate/openupgrade_20/` and run as part of OpenUpgrade, not
after it. They are written to be offered to OCA, and go one by one when the pinned
commit has them ([spike](spikes/hop_19_20.md)).

So there are three places for a repair, from general to one database:

1. **Upstream.** A mistake in OpenUpgrade is fixed at OCA. We never patch our
   copy.
2. **Our own steps** (`odoo_open_migrate/deviations/`). A general repair that
   OpenUpgrade does not have yet runs after OpenUpgrade on its hop, for every
   job. Each is listed here with where it stands upstream, and goes when the
   pinned commit has it.
3. **The job's recipe.** What one database needs: SQL before or after, an app
   renamed or left out. A fix of kind `skip` leaves one of our own steps out, so
   a job can do it another way with an `sql` fix beside it. The recipe runs
   last, only after a person says yes, and stays with the job.

## Our own steps

### `tax_tags_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** reported 2026-12-22, https://github.com/OCA/OpenUpgrade/issues/6200
- **Why:** OpenUpgrade leaves journal items and taxes on the old VAT tags, so
  every box of the VAT return is empty in 19.0 ([spike](spikes/tax_tags_19.md)).
- **What it does:** moves them to the new tags and compares every box, per
  company and month.
- **It stops the hop** when a posted amount would change, and names the boxes.
  For a manual entry, or a country where 19.0 redefined a box (Germany's 66),
  a person then decides in the recipe: correct those entries, or skip the step
  and accept that the VAT return of the old periods stays empty.
- **It warns**, and check 7 fails, for a tax that nothing posted uses but that
  19.0 counts the other way. Check such a tax by hand before using it.
- **Measured:** the Netherlands and Belgium.
