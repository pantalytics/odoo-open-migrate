# Spike: an Enterprise 19.0 database as Community, without Enterprise code

Question: Odoo has no way back from Enterprise to Community. Can a backup of an
Enterprise database become a working Community one on Odoo's own Community
image, with no Enterprise code on the worker?

**Answer, measured 2026-12-23: yes, on a filled 19.0 demo database.** 151
modules went out, the ledger is the same and every screen opens. The script
took about 30 seconds and the update after it 65 to 80.

## What ran

1. `odoo:19.0` with the Enterprise addons beside it, on PostgreSQL 16, demo
   data on: sales, purchase, stock, manufacturing, project, website, l10n_nl,
   and Accounting, Helpdesk, Documents, Sign, Knowledge, Planning, Field
   Service, Subscriptions, Quality, PLM, Approvals, Appointments, Timesheets
   and Studio. 287 modules installed.
2. Records without an xml id, as a customer's are: a contact, a product, an
   order invoiced and paid, a ticket, an article, a task, a Studio field with a
   value and its view.
3. A copy of that database, on the plain `odoo:19.0` image:
   Enterprise's modules out in `odoo shell`, then `-u all`. That script became
   [`runner/convert.py`](../../odoo_open_migrate/runner/convert.py).
4. Old against new: row counts of every model, the trial balance, every stored
   selection value against the values Community knows, every primary backend
   view rendered, and an order sold, invoiced and paid.

## What came out

| Check | Result |
|---|---|
| `-u all` on Community | exit 0, no ERROR |
| Posted entries, trial balance per account | equal, 22 of 22 accounts |
| Orders, tasks, contacts, products, stock, employees | same number as before |
| Primary backend views | 1177 rendered, 0 failed |
| Studio field, its value and its place on the form | kept |
| New order, invoice, payment | works |
| Selection values Community does not know | 1 kind: 2 window actions still name the `grid` view, to clean up |

**Lost, because only Enterprise has the table:** 118 models, 65 of them with
rows. Among them Helpdesk tickets, Documents, Knowledge articles, Sign
requests, Planning shifts, Assets, Approvals, Appointments and Quality checks. With them went their
messages (463 of 2,691) and attachments. A run has to name these and
their counts before it starts.

## Three things that went wrong first

- **Odoo's uninstall leaves the tables.** It drops a table only when it has the
  model's code. What stays holds on, by foreign key, to records the uninstall
  must remove. So: drop those tables first.
- **Worksheets are manual models of an Enterprise module.** Dropping those
  tables early breaks the uninstall of tasks. Only models with `state = 'base'`.
- **Uninstalling deletes what a module loaded, business records included:** 11
  of 42 orders and 20 of 141 tasks. Here that was demo data, but an xml id says
  nothing about whether a record is in use. The script forgets the xml id of a
  business record and keeps the record.

## Not measured

- A real customer's database, with its own modules and Studio models.
- 16.0, 17.0 and 18.0. The plan is to take Enterprise out on the version the
  backup has, then upgrade as Community.
- Odoo Online's in-between series.
- The screens in a browser, the website's pages and the VAT return. Views were
  rendered on the server.
- What Enterprise rules did to the numbers: deferred entries and assets stay in
  the ledger as posted, but nothing makes the next one.

No Enterprise code is in this repository, and none is needed to convert. It was used only to make the test database.
