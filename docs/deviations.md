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

So there are three places for a repair, from general to one database:

1. **Upstream.** A mistake in OpenUpgrade is fixed at OCA. We never patch our
   copy.
2. **Our own steps** (`odoo_open_migrate/deviations/`). A general repair that
   OpenUpgrade does not have yet runs after OpenUpgrade on its hop, for every
   job. A step can have a part just before OpenUpgrade too (`<name>.pre.sql`), to
   keep a value OpenUpgrade overwrites. Each is listed here with where it stands upstream, and goes when the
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

### `exchange_partial_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 18.0 can keep an exchange difference entry on the full reconciliation.
  OpenUpgrade copies the last partial reconciliation to hold it, amount included,
  so a paid invoice is open again for that amount.
  ([spike](spikes/hop_18_19.md))
- **What it does:** before OpenUpgrade, puts the entry on the last partial that has none.
  Without a free partial only the link goes, kept in `oom_exchange_move_id`.

### `stock_value_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 19.0 keeps a move's value positive. OpenUpgrade copies the negative value
  of goods that left, so their cost and the value of a return are negative. A FIFO
  receipt that was revalued loses the revaluation.
  ([spike](spikes/hop_18_19.md))
- **What it does:** sets both from the valuation layers of 18.0, which stay in the database.

### `uom_factor_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** OpenUpgrade turns a box of 10 into 0.1 unit, and leaves an imported
  unit without its reference unit.
  ([spike](spikes/hop_18_19.md))
- **What it does:** compares every unit with its size in 18.0 and sets the ones that differ.
- **It stops the hop** when a unit cannot get its size back, and names it.

### `sale_options_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** OpenUpgrade makes optional products normal lines with their quantity, so
  the total of every order with an option goes up, invoiced orders too.
  ([spike](spikes/hop_18_19.md))
- **What it does:** sets that quantity to 0 before OpenUpgrade, as 19.0 has it for an option not
  taken. The proposed quantity stays in the old tables, in `oom_quantity`.

### `purchase_lock_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** OpenUpgrade locks purchase orders by the company's setting: one locked by
  hand opens up, and with "lock confirmed orders" a draft is locked too.
  ([spike](spikes/hop_18_19.md))
- **What it does:** locks exactly the orders that were locked in 18.0.

### `hr_contract_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 19.0 has no state on a contract. OpenUpgrade makes a cancelled or draft
  one active, so its wage can become the present one, and writes today's department
  and job on old contracts.
  ([spike](spikes/hop_18_19.md))
- **What it does:** archives contracts not in force, sets the present one again, and restores
  department and job. An employee with nothing in force keeps the latest one, without
  contract dates; its end date is in `oom_date_end`.

### `fiscal_position_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 19.0 cannot say "no tax" in a fiscal position, and a new tax replaces the
  same taxes in every position. Some positions then give another tax than in 18.0.
  ([spike](spikes/hop_18_19.md))
- **What it does:** changes nothing: the right replacement is an accountant's choice.
- **It warns**, and check 7 fails, naming those positions. Give each a 0% tax or a
  tax of its own before using it.
