# Where we deviate from OpenUpgrade

An upgrade has layers, each with its own source and its own place to change:

| Layer | Where its upgrade comes from | Where we change it |
|---|---|---|
| Odoo's own apps, Community | OCA OpenUpgrade, at a pinned commit | upstream, at OCA. Until the fix is in: a step below |
| Odoo's own apps, Enterprise | Taken off before the first hop, open apps on the target ([enterprise.md](enterprise.md)) | nowhere, it is ours |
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
   job (`<name>.sql`). Where OpenUpgrade drops what the repair needs, a part
   runs before it (`<name>.pre.sql`). Each is listed here with where it stands upstream, and goes when the
   pinned commit has it.
3. **The job's recipe.** What one database needs: SQL before or after, an app
   renamed or left out. A fix of kind `skip` leaves one of our own steps out, so
   a job can do it another way with an `sql` fix beside it. The recipe runs
   last, only after a person says yes, and stays with the job.

## Our own steps

The steps of 16.0 to 17.0 were measured on 2026-12-22 on the filled 16.0 demo
database with the cases below added, first with OpenUpgrade alone and then with
the steps. What a transfer moves, what an automation writes and when an invoice
is due were then done in Odoo 17.0 itself. None of the wrong figures failed a
check: checks 1 to 6 count records and posted amounts.

### `fleet_contract_names_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** Odoo works the name of a vehicle contract out again when the kind of contract is
  written, and an update writes the kinds the app came with. "Lease van Anna" becomes
  "Leasing Brand/Model/Plate" on every contract of that kind.
- **What it does:** keeps the names before the hop and puts them back after it.

### `payment_terms_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** "60 days, end of month" loses its days when "days after" is empty,
  so an invoice is due at the end of its own month. "2 months, end of month"
  loses the end of the month, and "1 month and 15 days, end of month" the month.
- **What it does:** before OpenUpgrade, writes these terms as days, which
  OpenUpgrade converts right.
- **It warns** for a term in use that counts in months. 17.0 has no months, so
  one counts as 30 days, with OpenUpgrade alone as well.
- **Measured:** the due date for each of 365 invoice dates. "60 days, end of
  month": all as in 16.0. "2 months, end of month": 352 as in 16.0, 13 a month
  off. "1 month and 15 days, end of month": 356, and 9 a month off.

### `tax_group_accounts_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** the payable, receivable and advance accounts of a tax group are
  copied with a key that never matches, and before the group has its company.
- **What it does:** keeps the accounts before OpenUpgrade and puts them back
  after it. An account set on the group wins; the company's default only fills
  an empty field.
- **Measured:** an own group and the 6% group of the Dutch company, both empty
  with OpenUpgrade alone.

### `invoice_pdf_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** the main attachment of every customer invoice becomes "the invoice
  PDF", also a photo or the customer's purchase order. 17.0 then mails that file
  as the invoice.
- **What it does:** only the PDF 16.0 made itself, named after the invoice's
  number, stays the invoice. Other files are ordinary attachments again; 17.0
  makes the PDF when it needs one. A database that names its invoice PDFs
  another way gets new ones made as well; the old ones stay attached.

### `open_transfers_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** 17.0 has one quantity where 16.0 had reserved and done. OpenUpgrade
  adds them (5 reserved, all 5 done, becomes 10) and takes the reserved one in
  the product's unit (2 dozen becomes 24 dozen).
- **What it does:** a line has what was done, marked as picked, or else what was
  reserved. The reservation on the stock follows.
- **It warns** for a transfer with more done on it than there is a stock record for.
- **Measured:** seven transfers validated in 17.0. Each moved what was done, or
  what was reserved when nothing was, and left the rest as a backorder.

### `project_tasks_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** 16.0 closes a task by its folded stage, 17.0 by its state.
  OpenUpgrade closes only tasks that were also marked ready or blocked, so most
  finished tasks are open again, and tasks that depend on them wait.
- **What it does:** a task that was closed is closed (canceled when it was marked
  blocked), and a task waits only for one that is open.

### `server_actions_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** an automation that sets a field to a fixed text, number, selection or
  record writes an empty value: OpenUpgrade copies the value only for a Python
  expression, and fills fields 17.0 only shows.
- **What it does:** puts the value back.
- **It warns** for an action that creates a record with more than a fixed name,
  which 17.0 cannot do.
- **Measured:** nine kinds of value, run in 17.0.

### `nl_company_registry_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** 17.0 dropped the KVK and OIN fields of `l10n_nl`, and OpenUpgrade has
  no script for that module. A Dutch electronic invoice needs the number.
- **What it does:** the number becomes the Company ID, and the Peppol address
  where that is empty. Nothing a person entered is overwritten.
- **It warns** for a contact whose Company ID holds something else.

### `private_contacts_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet; OpenUpgrade does this on purpose, for privacy
- **Why:** 17.0 has no private contacts. OpenUpgrade writes ***** over their
  details and moves only an employee's home address to the employee.
- **What it does:** changes nothing. Showing private details to everybody is the
  customer's decision.
- **It warns** for each private contact that is no employee's home address. The
  details are in the table `ou_res_partner_private`.

The four steps of 17.0 to 18.0 were measured on a 17.0 database with a case of each
(`tests/integration/test_steps_18.py`), against what 18.0's own code computes.

### `leave_hours_17`

- **Hop:** 16.0 to 17.0
- **Upstream:** not offered yet
- **Why:** 17.0 keeps the hours of a time off request beside its days. The column stays empty for
  every request there was, so a leave type in hours shows that nobody took any.
- **What it does:** days times the hours of a working day of that employee, as 16.0 showed it.

### `leave_days_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** a request in hours that waits for approval is worked out again during the update, when
  its new fields for the hours are not filled. In the filled database three days became one.
- **What it does:** puts the days and hours back.

### `pos_tokens_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** OpenUpgrade gives every point of sale a new access token, so that a new column does
  not have the same value everywhere. Where self-ordering was installed there was one already,
  and it is in the QR codes on the tables.
- **What it does:** puts the old token back, unless two points of sale had the same one.

### `fleet_contract_names_18`

- **Hop:** 17.0 to 18.0
- **Upstream:** not offered yet
- **Why:** Odoo works the name of a vehicle contract out again when the kind of contract is
  written, and an update writes the kinds the app came with. "Lease van Anna" becomes
  "Leasing Brand/Model/Plate" on every contract of that kind.
- **What it does:** keeps the names before the hop and puts them back after it.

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

### `one_number_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 19.0 has no mobile field on a contact or a lead. OpenUpgrade joins the two
  numbers as "phone // mobile" when their text differs, so the same number written with
  other spaces is in the field twice, and nothing can dial that.
- **What it does:** the same number: the phone as it was. Two that differ stay together, as
  neither may be lost; check 13 says how many and where to find them.

### `applicant_skills_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 18.0 moved an applicant's skills to the candidate and left the old table
  `hr_applicant_hr_skill_rel` behind. The 19.0 script makes a table of that name and stops
  the hop ("relation already exists") on a database that was 16.0 or 17.0 before.
- **What it does:** before OpenUpgrade, gives that table another name (`oom_old_...`) when no
  field uses it.

### `enterprise_links_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** 19.0 merges Employee Contracts into Employees. A database that ever saw Enterprise's
  code still lists its links that wait for Employee Contracts. Everything they wait for is there
  now, so they are marked to be installed, and there is no code: Odoo reports modules in an
  inconsistent state at every update.
- **What it does:** before OpenUpgrade, no Enterprise module that is not installed installs by
  itself any more. Taking Enterprise off does the same for the earlier hops.

### `fleet_contract_names_19`

- **Hop:** 18.0 to 19.0
- **Upstream:** not offered yet
- **Why:** Odoo works the name of a vehicle contract out again when the kind of contract is
  written, and an update writes the kinds the app came with. "Lease van Anna" becomes
  "Leasing Brand/Model/Plate" on every contract of that kind.
- **What it does:** keeps the names before the hop and puts them back after it.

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
