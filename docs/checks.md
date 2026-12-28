# What is compared, and what is known to differ

How the quality checks look at a customer's data and screens after an upgrade. The list
of checks is in [plan.md](plan.md), section 5; what each returns in [API.md](../API.md).

`ref` is the backup as it came in, `work` the upgraded database. Both are on one PostgreSQL, and
every query is read-only.

## Check 13: every value

**What.** Every stored column of every table with an `id`, for the records that are on both sides;
the links between records (many2many); values per company (`ir.property` up to 17.0); the next
number of each series and the next id of each table. The customer's own fields and tables, and
those of apps that are not Odoo's, are columns and tables like any other. There is no list of
columns to look at, only one of what may differ.

**How.** One number per column over the whole table on each side
(`bit_xor(hashtextextended(value, id))`). Equal numbers, equal values. Only a column that differs
is read again, per 20,000 ids and then per record, and the two values themselves are compared
here. Two values are the same when they say the same: a number written another way, an empty text
and nothing, a text that became one per language, or HTML with the same words.

**After a rename** the column is found through `compare.MOVES` (tables) and `data/renames.json`
(columns, read from OpenUpgrade's scripts by `scripts/fetch_renames.py`). A record that got
another id is found through the column in which OpenUpgrade keeps the old one
(`compare_known.OTHER_IDS`).

**What came with an app** (it has the xml id of a module) and that nobody changed since is the
app's: a new text there is what an upgrade is for. The same record changed by a person is compared
like the customer's own.

A difference fails the check, with the model, the field, how many and the first ids, never the
value. What Odoo changed on purpose and a person may want otherwise goes to `attention`. What changes a VAT return (`compare_taxes.py`) is `first` there.

## Differences a hop is meant to make

`compare_known.py` has them, each with its reason beside it. They were measured on a database with
forty apps and records in each, per version (`tests/fixtures/filled/customer*.py`). Four kinds:

| Rule | Means | Example |
|---|---|---|
| `one_of` | the old value has one new one, or a few | a requisition `ongoing` is `confirmed` in 18.0 |
| `was_empty` | an empty field is filled, a filled one stays | the end date of a production order in 17.0 |
| SQL on one side | the value is read where it is now | "storable" is a mark on goods in 18.0 |
| `ANY` | not compared | a name made of other fields; those are compared |

What is `ANY` is not seen when it is damaged. Per hop:

| Hop | Not compared, and why |
|---|---|
| every | `res_model_id` of an activity, `model_id` of a server action and of an access right (numbers given out again; the model's name is compared), a file's place, size and type (check 5 has its content) |
| 16.0 to 17.0 | private contacts (17.0 has none; their details are hidden, check 7 says whose), the order of price lists (numbered again), the name of a cron (follows its action) |
| 17.0 to 18.0 | an applicant's phone (one number is left: named), the progress of a task (a part of 1, was of 100), the name of a vehicle and of an analytic plan with its parents, the quantity a reordering rule proposes |
| 18.0 to 19.0 | VAT boxes on journal items and taxes ([tax_tags_19](spikes/tax_tags_19.md) measures those), the chance to win a lead, who made a candidate, the unit on an expense, paths of categories, the usual stock account of new product categories where nobody chose one, the address `/default-main-menu` of the top of a website menu (`#` once an item is put under it) |

Models of the program itself (`ir.model*`, `ir.module*`, message subtypes) are not compared.

A new difference on a good result is measured first: what wrote it, on which records, and is it
lost for the customer? Lost is a step in [deviations](deviations.md). Meant is a line in
`compare_known.py`, as narrow as it can be, with the reason.

## After Enterprise

A record of an Enterprise app is one of an open app's now, sometimes in a model of the same name
with other ids (`helpdesk.ticket`). The load scripts write down which became which (`kept.moved`),
and check 13 compares it with that one; what points to it (a link, the model and id on a message
or a file) has to point there too (`compare_opened.py`). A model of the same name nobody wrote
that down for is not compared one by one, and the check says which.

A draft entry of a loan or an automatic transfer that the open app planned again is gone, and others
came (`kept.replaced`, `kept.made`). Check 1 expects that only when the backup says that each one
that is gone was a draft, and with their items: one posted entry less, or one more than was said,
still differs (`compare_expected.py`).

Meant, and no difference: what a contract of the open app invoices now is not invoiced from its
order (`_contracts`); the file of a document hangs on a field of the open app's record; an edited
dashboard has its edits in the file (check 5); the mail of a campaign's activity is a draft for
nobody by itself, and what a shared mail sent for the second activity is on that one's copy
(`_campaigns`); the activity of who still has to approve a request has the open app's type
(`_approvals`); a transfer of a rental that is cancelled and a move that is split per serial number,
each only when it adds up (`rentals`); a file on a filled in
worksheet is on the work order that worksheet is on, no other, and the one of a question is called
after the question (`_worksheets`); the model of a worksheet's design, with its rights and the window
Enterprise made for it, went with Enterprise (`compare_enterprise.worksheets`); what an open app brings with it, such as an access rule on
its own model or the analytic account of a project it makes (`CAME_WITH`, check 1); and rights an
open app gives to who runs Odoo, or that Enterprise's Accounting or Marketing Automation gave the
same group (`GIVEN_OPEN`, check 6), which are named.

## Check 6: users

Users, passwords, second step, companies and groups with everything they imply. An added right
fails, whoever got it, unless the hop gives it to everybody who has another one
(`compare_users.GIVEN`). A right that is gone is named.

## Checks 9 and 14: does it open

Odoo itself looks (`odoo shell`, `screens/`): each active view is put together with everything
that extends it and checked; each menu's screen is asked for as the browser does and one record
read; website pages as a visitor, portal pages as a portal user. Then every automation, server
action, scheduled action, filter, template, report, record rule and own field is read for names of
models and fields. Code is parsed, never run.

**A view of the customer's own that does not fit**, in this order:

1. it is written the way the new version writes it, with nothing left out: `<tree>` is `<list>`,
   `attrs` and `states` are an expression per attribute (`screens/modern.py`);
2. the fields that are gone are taken out, then the parts that hang on them;
3. it is switched off.

After each step the screen has to open. The view as it was stays in the database, switched off, as
"<name> (before the upgrade)". Each is named with the field and where to find it. A view of Odoo's
that does not open is never touched: that fails check 9.

## What can still go wrong unseen

- What the source does not have cannot be compared: a new field with a wrong first value, or a
  line made too many on a model where the hop makes lines itself (`compare_data.HOP_MAKES`).
- The columns above under `ANY`, and quantities on lines that were optional on a quotation (19.0
  makes them normal lines, and nothing keeps which is which; check 1 counts them).
- A calculated field that is not stored, when the new version works it out otherwise.
- Whether an automation still does the right thing. That it names nothing that is gone is looked
  at, not what it does.
- A template that only fails on a certain record, and what a report looks like.
- A text that has a language more than it had.

## The tests

`tests/integration/damages.py` has some eighty ways to damage a result: each is done to an upgraded
database, and the check named beside it must fail (`test_docker_damage.py`). The same test first
wants every check to pass on the result as it is.

## Time and memory

2026-12-23, on a shared machine with 4 cores.

| Database | Check 13 | All checks | Of which opening the screens |
|---|---|---|---|
| filled, 250 apps, 100 to 150 MB, 18.0 to 19.0 | 12 s | 75 s | about 50 s |
| the same, 16.0 to 19.0 | 14 s | 64 s | about 45 s |
| the same with a million journal items and a million messages, 1.1 GB | 36 s | | |

On the large one check 1 took 18 s, checks 5 and 6 a second each. PostgreSQL's container used at
most 2.1 GB, its shared buffers included, and the worker itself 85 MB: rows are never read whole.
