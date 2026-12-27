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
as author, and a module by Odoo under LGPL-3 that Odoo Community's own repository does not have for that
version (`data/odoo-<series>.json`; `backup_dump.enterprise`). A vendor's module is an app like any other; when it depends on
an Enterprise module it needs code that does not, or is left out.

## Taking Enterprise off

`community/strip.sql`, one transaction, in this order because each step needs the one before:

1. **Who owns what.** A model or field goes when an Enterprise module has its xml id and no module
   that stays has one. Custom fields (Studio, `x_`) stay, except those that point to something that
   goes. So does a custom model, unless it is the design of a worksheet.
2. **Selection values** only Enterprise knows, on Community's own records: the value is noted and
   the record gets none, or the first value where one is required.
3. **Views** of Enterprise, on Enterprise's views, of its models, and of its kinds (gantt, map, ...).
   The customer's own among them are kept for the export, and so is a view of any module that
   somebody edited by hand (`arch_updated`): the update of the modules writes over it.
4. **Chatter, files, ratings** on records that go get the model name `oom:<old>`, so deleting the
   model leaves them alone. Field changes, activities, email aliases, mail templates with the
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
and files. Running one twice changes nothing. What each script uses of the open apps, their models,
fields and methods, is in `community/needs.json`. That is looked at first (`plan.load_script`): when
the pinned commit has not got all of it the step stops with `open_app_does_not_fit` in the log,
before the script writes anything: pin a commit that has them.

A record of an Enterprise model may have another id in the open app. Each script writes down where
its records went (`kept.moved`), and a script that links to one asks for the new place
(`kept.now`), so the order of `plan.LOADS` counts: tickets before work orders and signed documents,
all of them before the files that are about them. Up to 17.0 a value per company is a row of
`ir_property`; `kept.properties` reads those as the columns 18.0 made of them.

**Marketing Automation** (`loads/marketing.py`, then `loads/marketing_people.py`):

- **Every campaign is stopped**, or the old and the new Odoo would both send. Starting one goes on
  where each participant was. A responsible who is gone stays empty: who starts it becomes that.
- **Nobody gets a mail twice.** What was done is done. A planned activity stays planned only for a
  running participant whose record exists, and when it was neither done nor planned already, also
  under a second participant for the same record. Every other one is cancelled with its reason. A
  mail that went while its activity was still planned is an error a person looks at.
- **Mailings stay the same records**, with their design, traces and clicks, so the figures are the
  old ones. Two activities that shared one each have their own; the second gets a copy.
- **Test participants** come along, marked as a test: in no figure, and no job runs them.
- **No place here:** an activity of a kind or trigger we do not know (WhatsApp), with all that
  follow it, and a campaign on a model this Odoo has not got, also when an open app has those
  records under another name. They are in the export and named in the report.
- **The same people get in.** Enterprise's filter alone decided that; the app has more conditions, so
  each is set only where it changes nothing. The load then counts whom the filter finds and whom the
  campaign takes in, and names a difference in the report, with the numbers in the campaign's chatter.

  | Filter of a campaign on mailing contacts | Here |
  |---|---|
  | asks for a list, or for one of several lists | the filter, and Mailing Lists empty: that would keep out who unsubscribed. They get in, and get no mail |
  | asks for members of a list who did not unsubscribe | the filter and Mailing Lists, which says the same |
  | none, or one that others fit as well (a list *or* something else) | the filter and All Contacts |

  The lists on a mail are no condition of who gets in: Odoo reads them only for a mail to a mailing
  list. On the campaign they would shrink it, so its chatter has their names instead.
- **A filter that is more than values** (`user.id`, `uid`, `context_today()`, `ref`) lets nobody in,
  and the report counts them. Enterprise does the same: it refuses such a filter on a campaign with an
  activity, and one that is in the database all the same ends in an error, for the scheduled action
  and for Start (measured on 18.0 and 19.0, 2026-12-26). The old text is in the campaign's chatter.
- **Whose rights a filter has.** In Enterprise those of the user of the scheduled action that syncs the
  participants, whoever pressed Start: OdooBot unless somebody changed it, and OdooBot sees every
  company (measured on both, 2026-12-26).
- **The responsible's rights** count here: a record they may not see does not get in. The load counts
  those too, unless the campaign has no responsible yet.
- A server action that added a tag or a list stays a server action; it is not made into the app's own
  Add Tag or Add to Mailing List. A double opt-in on a click still goes by the click, not by the
  app's confirm link.
- A filter that cannot be read lets nobody in; one that reads but does not work stays as it was, and
  the campaign does not start. The old text is in the campaign's chatter either way.

The words in the database were compared on 2026-12-26 with the field values stored in our own 18.0 and
19.0 test databases, and those for texts (`sms`, `sms_*`) with what SMS Marketing Automation offers there.
Both write `canceled`; `cancelled` is assumed, for an older version.
A word that is not here is named, never guessed at:

| | |
|---|---|
| Campaign | `draft`, `running`, `stopped` |
| Activity | `email`, `sms`, `action` |
| Trigger | `begin`, `activity`, `mail_open`, `mail_not_open`, `mail_reply`, `mail_not_reply`, `mail_click`, `mail_not_click`, `mail_bounce`, `sms_click`, `sms_not_click`, `sms_bounce` |
| Delay, validity | `hours`, `days`, `weeks`, `months` |
| Participant | `running`, `completed`, `unlinked` |
| What it had | `scheduled`, `processed`, `rejected`, `canceled` or `cancelled`, `error` |

**Planning** (`loads/planning.py`, then `planning_project.py`, `planning_sale.py` and
`planning_repeats.py`):

- **Shifts are as they were**: draft or published, with their hours, percentage, note and properties.
  Nobody gets a mail, and the next Publish says nothing about a shift people had heard of already,
  except one that was changed since. What was sent of that one was not kept: employees see it as it is
  now until the next Publish, which mails that it was changed. The report says how many there are.
- **What a shift is for:** its project and task (Open Planning: Projects) and its order line (Open
  Planning: Sales) come along when the backup had them, also on the next shifts of a repeat. The
  backup itself says which field pointed to a project or a task. One that is gone, or of another
  company than the shift, is left out and counted in the report.
- **Settings:** a service that was planned has Plan Shifts and its role. A company keeps how many months
  ahead repeats are made (24 at most) and what employees can do: `switch` is Ask to swap a shift,
  `unassign` is Give back a shift. The days before only counted for giving back (measured on 18.0,
  2026-12-26), so a company with `switch` gets none. In Enterprise a server call to ask for a swap
  worked with `unassign` too; here it is one or the other.
- **A repeat is worked out from its shifts**, because the table keeps the rule and no first time: the
  rhythm most of them are in, by the clock of the person. A shift that was moved or changed by hand
  is marked, so a later change of the whole repeat leaves it. One that was deleted stays away, also
  the last one. A repeat with no shifts to come makes no new ones.
- **Rights:** an Administrator stays one. The right User only showed the own schedule, which
  everybody sees here: who plans has to be given Planner, and the report says so.
- **No place here:** old links to a schedule, a sales order without a line, a shift without a start or
  end, a message on a shift, a template's own name, the link of a role with rental orders.

**Accounting** (`loads/accounting.py` and `payments.py`; `loans.py`, `deferrals.py`, `transfers.py`,
`fiscal_categories.py` and `bank_sync.py`):

- **No posted entry is made, changed or booked again.** Every account has the same balance on every
  day. The new records are linked to the entries that are there, and go on from them.
- **A module comes only when there is something for it** (`WITH` in `community/plan.py`). Enterprise has the
  columns of a deferral on every journal item and installs its bank connections by itself, so that a
  module was there says nothing: a row does.
- **Loans:** Enterprise moves the principal of the next twelve months to the short-term account on
  every payment day and back the day after. Open Accounting leaves it there and moves what is new.
  So Enterprise's drafts go, and the app's come for the same payments: on each payment day both have
  the same on every account. In between, short and long term are apart, where Enterprise had put them
  back together. A payment in the past that was never posted is not made up: the loan shows it.
- **Deferrals:** both apps make the same entries, so Enterprise's drafts stay and are linked. A cutoff
  that was generated for a month is known with its reversal: that month is not generated twice. The
  settings are one set for expenses and revenue together; the report says when they differed.
- **Automatic transfers:** drafts of one that runs on go, and the app books that period itself. An
  amount booked late in a period that was moved is still moved. What Enterprise does with the
  percentage of a line with a filter is not in its documentation: such a transfer runs on only when
  its own entries show the same division, else it is a draft to check and start.
- **Fiscal categories:** the percentage is on the account in 19.0, and here on the category. Accounts
  of one category with other percentages come into categories of their own. It is taken as the part
  that is not deductible. The names of the tables up to 18.0 were not verified.
- **Bank connections do not come along.** The keys are thrown away in the first step
  (`strip.sql`): every column of a connection that is not on a short list, the field changes, and
  where a message quotes one. `data/bank_connections.csv` in the export says which journal had which
  account, bank and last transaction, to connect again. What is there is not booked again then.
- **No place here:** the asset group and properties of a loan, payments a loan closed early never
  made, a percentage per vehicle or on an account without a category, a transfer that Open
  Accounting refuses. They are in the export and counted in the report.

**Barcode** (`loads/barcode.py`): barcodes, packagings, nomenclatures and transfers are Community's own
and stay. The settings per operation type go into Open Barcode's: which scans are required, extra
products, validating without scanning. Two settings that asked for the same are one here. A scan of
a location or package is not required when Storage Locations or Packages is off, or nobody could
validate. What the app has no setting for (a scan of the product or lot itself, showing reserved
serial numbers) is named, and never replaced by a stricter one.

**Rental** (`loads/rental.py`, then `rental_orders.py`, `rental_stock.py` and `rental_website.py`):

- **An order stays the same record**, with its lines, prices, amounts and invoices. Nothing is worked
  out again: a price only changes when somebody changes the rental.
- **What was picked up and returned** are records in Open Rental. Enterprise kept a number per line, so
  each line gets a pick-up and a return of that number. Where stock moved, there is one per move and
  per serial number, with the date of the move; without, the period of the order is the date, as far
  as it has passed. Nobody is named as the one who did it.
- **Stock does not move.** Goods at customers stay in the location they were in, which becomes the
  Location of Rented Goods. The moves are linked to the pick-up, so a return brings back those goods.
  A pick-up has one serial number, so a done move of several is split per number: together the same
  quantity and value, and check 13 looks whether that adds up (`compare_opened.py`).
- **Open transfers of a rental are cancelled**, and what they held is free. A rental in the app makes no
  transfer: one that stayed open would move the goods a second time. The report counts them; pick up
  and return on the order.
- **Serial numbers:** a quotation keeps those that were chosen, an order those that are out and those
  that still go out. When Inventory and the order do not say which piece is out, none is guessed: the
  app asks for it at the return.
- **Prices:** per period, price list and variant. The app has one late price and one preparation time
  per product, not per company: the main company's comes along and the report counts the others.
- **Late costs** on an order are linked to the rented line when there is only one.
- **Website:** the days it is closed, the shortest rental in hours (a month is 30 days) and the time
  zone, when all websites of the company have the same.
- **No place here:** an order without a period, or with a return that is not after the pick-up (it is an
  ordinary sales order now), a price in another currency than its price list, a price of a variant
  or for a period that is gone, a price of a product that is not rented out. They are in the export
  and counted in the report.
- **The names of the columns** were read from a 19.0 database only. The stand-ins came along from 17.0
  too, with those same names. One that an older version calls something else is not read, and its
  values are in the export.

**Approvals** (`loads/approvals.py`, then `loads/approvals_purchase.py`):

- **It goes in with SQL**, because the app lets nobody write a status or an answer. Each request has its
  status, answers, history, files and dates. When an answer was given had no column: the history says
  it, and nothing is guessed.
- **Nobody is asked again.** Who still has to answer keeps the activity with its date; who had none gets
  one, without a mail.
- **The minimum of a request** is never more than the people on it. An approval type can have changed
  after somebody asked, and one more than there are would refuse the request at the first yes.
- **A subject that was only the number** becomes the number, and the approval type the subject. New
  requests count on.
- **Own requests:** allowed on an approval type where somebody had approved their own, and on a request
  that waits for its own requester. The report names it, so that it can be turned off.
- **A refusal** always refused the request. Here one of an approver who is not required only does when the
  minimum cannot be reached any more.
- **Rights:** Officer sees all requests, Manager also sets up the types. Neither goes further than it did:
  in Enterprise `group_approval_user` reads and writes every request of the companies the user is in,
  also as neither requester nor approver, and cannot change a type (measured on 18.0 and 19.0,
  2026-12-26).
- **No place here:** a payment method, the warehouse of a product, a request without a type, the archive
  (an archived request is in the list), the properties a type gives its requests since 19.0.

**Appointments** (`loads/appointments.py`, then `loads/appointment_bookings.py`):

- **The meeting is Community's** and is not touched: a booking is made beside it, with its customer,
  answers, places and how it stands. Nothing is mailed. An archived meeting has a cancelled booking.
- **Links with a code** (`/book/<code>`) go on working. The page of all types has another address, and the
  link to change or cancel one booking in a mail from before does not work: both are counted.
- **Reminders** to a customer come from Open Appointments, as the type says, and only for a moment that is
  still to come. Those to the staff are the calendar's own, as they were. A booking whose own
  reminders differed from its type is counted.
- **Rights:** the right on Appointments holds the one to change contacts here. Who had the first and not
  the second does not get it, and is counted: a move gives nobody more than they had.
- **No place here:** a meeting without a length or of a type that is gone (it stays in the calendar), a
  link without a type or with a code that cannot be, the maximum number of bookings, the type's own
  mails (standard ones go out), an answer without a booking.

**Timesheets** (`loads/timesheets.py`, then `loads/timesheets_sale.py`):

- **Hours are Community's own:** no line, amount, order item or invoice changes. A validated line is
  approved with SQL, and each employee has one closed period up to the last validated date. Who
  approved, and when, was never kept: it is empty. A line in a closed week that nobody validated is
  open, and counted.
- **Invoicing approved hours only** was a setting of the database and is one of each company. What an
  order item says is delivered is not worked out again; items where that would give another number
  are counted.
- **A running timer goes on** from when it was started. One per person: of more, the last. A paused one,
  a second one, and one on something without a project are in the export with their times.
- **Reminders** to write or approve hours start with the week or month that runs now.
- **No place here:** an approver without the right to approve, or without access to the company.

**Worksheets** (`loads/worksheets.py`, after `field_service.py`):

- **A design is a model of its own there**, which somebody drew in Studio. `strip.sql` takes that model
  off with Enterprise and keeps its list of fields (`asked`) and its forms with every change on them
  (`shown`). A model of the customer's own that a design only points to stays. The questions, their
  order, headings and what is a picture or a signature are read from that.

  | Field | Question |
  |---|---|
  | `char`; `text`, `html` | Text; long text |
  | `boolean`, `date`, `selection` | Yes or no, date, choice |
  | `integer`, `float`, `monetary` | Number. 0 stays 0: the backup does not say that it was filled in |
  | `binary` shown as an image or a signature | Photo, signature |
  | `datetime`, a link to a record | Text: the moment in the time zone of the company, the name |
  | A list | Long text, a line per line |
  | Any other `binary`, or a picture that cannot be read | A file of the work order, its name as the answer |
  | On no form, but filled in | On that worksheet, after the rest |

- **A filled in worksheet** is on the work order of its job, with its files and messages, and in the
  report of that order. One nobody opened yet is there empty when the job is still to do.
- **What a new job of a project got** is what a work order of a type gets: a type with the name of the
  project.
- **No place here:** worksheets of quality checks and of maintenance requests, worksheets of a task that is
  no job, and who signed when only the picture was kept. A field that only showed a value of another
  record had nothing of its own.

**Every module is updated**, also for a backup that is on 19 already, where a Community backup is
not ([spike](spikes/same_version.md)). Enterprise's modules change records of Community's own, such
as the place of a menu, and only an update puts those back. Updating only some modules could not be
shown to be enough: which records Enterprise touches is in code we do not have. Measured on the
stand-ins, whose helpdesk moves Project's menu under its own: without the update the menu ends
without a parent, with it the menu is back in its place (`tests/integration/test_docker_enterprise.py`).

## What stays behind

`community/settle.py` writes one zip, a separate download: a CSV per table with the names of what a
row points to, the files, the messages with their field changes, the ratings, and the views that are
not as they were. A file that Documents shows stays, also when the record it was attached to does
not come along: it becomes the file's own content. Then the schema is dropped: nothing of this is in
the result.

**Files** are all of them: of a record, of a field (`files/<model>/<id>/<field>/`), of a column, and
those Odoo kept in the database. `files.csv` lists each attachment with its record, field and path,
and a link with its address. Only what is in the zip is deleted; a file that is neither there nor in
the new Odoo stops the step. What is only counted is in `report.community.notes`
([API.md](../API.md)).

**Views.** One of the customer's own that no longer fits keeps the parts that do, or is switched off.
One of Odoo's that somebody edited in the view editor:

| The backup is on | What becomes of the edit |
|---|---|
| 19 | Written back after the update. A part that points to Enterprise goes, and the view is reported |
| 16 to 18 | Not kept: the new version has another view. The edited text is in the zip, and the view is reported |

A Community backup of 16 to 18 loses such an edit on its hops too; it is reported and in the zip the
same way (`editedviews.py`, [spike](spikes/edited_views.md)). An edit that did not go through Odoo's own `write` (a module or SQL that wrote the text as
the system user) is not marked in the database and is not found.

## Checked

The quality checks run as always; the trial balance and open items must be equal to the cent.
Messages and files on a model that only one side has are not counted in checks 1 and 5: what came
along is in `report.community.tables`.

`python scripts/try_enterprise.py 19.0` runs it on stand-in modules
(`tests/fixtures/enterprise_stub`): Helpdesk only, or with `--all --open-apps` every app that has a
load script, in one database with links between them. `check_all.py` there looks at the result record
by record, `check_services.py` does the same for appointments, hours and worksheets and then works on
with them, and `check_books.py` lets a year pass and compares every account at each month end (`tests/integration/test_docker_enterprise_all.py`). That taking Enterprise off without its code works on a filled
Enterprise 19.0 demo with 151 of its modules was measured before this was built, with a simpler
script ([spike](spikes/enterprise_to_community.md)).

**On real Enterprise databases**, made with Enterprise 18.0 and 19.0 on made-up data that is hard on
purpose (own fields and automations, changed views and templates, several companies, odd names):
all steps run to the end and the trial balance, open items, stock and files are equal. What stays is
for a person to read: an automation the customer made on an Enterprise screen has nothing to work
on, and the report names it. The backups are not in this repository.

The loads of Marketing Automation, Planning, Barcode and Approvals have not run on those databases yet, nor
those of Appointments, Timesheets and Worksheets: of the first four what Enterprise does with the same data
was measured there, and the columns and words it stores; of the last three the names of the columns, on 19.0.

Not measured yet: a real company's own Enterprise database, and 16.0 and 17.0 with real Enterprise.

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
