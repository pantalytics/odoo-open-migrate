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
   job. Each is listed here with where it stands upstream, and goes when the
   pinned commit has it.
3. **The job's recipe.** What one database needs: SQL before or after, an app
   renamed or left out. A fix of kind `skip` leaves one of our own steps out, so
   a job can do it another way with an `sql` fix beside it. The recipe runs
   last, only after a person says yes, and stays with the job.

## Our own steps

The four steps of 17.0 to 18.0 were measured on a 17.0 database with a case of each
(`tests/integration/test_steps_18.py`), against what 18.0's own code computes.

### `payments_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** 18.0 stores the journal and the state on the payment itself.
  OpenUpgrade fills the journal of an internal transfer with its destination, so
  both payments of a transfer swap banks. It looks for `payment_state = 'paid'` on
  the payment's own entry, which only an invoice has, so every payment stays
  "in process", also one that is matched with the bank.
- **What it does:** takes the journal from the journal entry, and sets `paid` by
  the rule of 18.0: matched, or all its invoices are paid.

### `stock_dest_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** OpenUpgrade gives every move the destination of its transfer or its
  operation type. A scrap from a receipt then went to stock, and a part taken out
  in a repair went to production. The stock today is right, the stock of a past
  date and the moves report are not. An open repair would put its parts in the
  wrong place.
- **What it does:** moves that are done, and moves of a repair, get back the
  destination they had in 17.0. A move still to do keeps OpenUpgrade's.

### `company_values_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** 18.0 keeps a value per company on the record instead of in
  `ir.property`. OpenUpgrade has no script for the subcontracting location of a
  vendor (nor for `l10n_vn_edi_symbol`), and skips a record's value that was set
  for all companies at once (imports and data files make those).
- **What it does:** fills what is missing, for every company-dependent field of
  any app. A value that did arrive is left alone.

### `sale_analytic_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** 17.0 has an analytic account on the sales order and puts it on each
  invoice. 18.0 only looks at the order line, and OpenUpgrade leaves the account
  behind: an open order would be invoiced without it.
- **What it does:** adds the account, for 100%, to the lines that are not fully
  invoiced or cancelled, as 17.0 would have done on the invoice.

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
