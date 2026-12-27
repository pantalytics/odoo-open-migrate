# Spike: records that came with an app and are gone after a hop

2026-12-23. In a filled 18.0 database 24 contacts, 7 contact tags with their links and 12 vendor
prices were gone after the hop to 19.0, and no check said so. People reuse demo records for real
ones. Which step deletes them, and what of it should stay?

## What deletes them

Odoo itself, at the end of every update of modules: `ir.model.data._process_end`
(odoo/addons/base/models/ir_model.py, Community). It looks for records with an xml id of a module
that was updated, not `noupdate`, and that no file of the module loaded this time. Those are taken
to be data the module no longer ships, and are deleted (`_process_end_unlink_record`). A hop
updates every module without demo data in the files it loads, so everything demo data brought is
in that list. What a foreign key without cascade refers to survives, by the refusal of PostgreSQL;
OpenUpgrade logs "Could not delete obsolete record". The rest goes, with what cascades: tags off a
contact, the prices of a vendor.

It does not look at who changed the record, or at what refers to it.

## What ran

`tests/fixtures/filled/customer.py` on forty apps with demo data, 18.0 to 19.0, and the lines
`Deleting <id>@<model>` in the log of the hop. First as it was, then with `keep/oom_keep` loaded
beside Odoo (`--load`), which says of each record whether it stayed.

| Hop | Without | With `oom_keep` |
|---|---|---|
| 17.0 to 18.0 | 32 contacts and 7 contact tags deleted | those a person changed or uses stay |
| 18.0 to 19.0 | 24 contacts, 7 contact tags, 12 vendor prices deleted | 10 contacts and 5 tags stay; 14 contacts, 2 tags go |

Also not kept in the second run, all untouched: 29 states of countries that Odoo dropped, 4 demo
surveys with their 56 questions, 128 answers and 9 responses, a demo mailing.

## What was chosen first

Replaced by the second look below.

`oom_keep` takes the place of the one function that deletes. A record stays when

1. a person made or changed it (`create_uid` or `write_uid` is not Odoo's own user), or
2. a row that no module shipped refers to it, through a foreign key or a many2many table.
   Followers, messages and settings of a user do not count: Odoo writes those beside every record.

It then only loses its xml id, so the next hop does not look at it again. Screens, menus, rights
and the other parts of the program itself always go.

- `noupdate` on every xml id before the hop would also keep them, and with them every screen and
  right the new version dropped. Not taken.
What still goes is named on the result by check 13: how many of each model, with their names.
A record of an app that a person changed and that is gone all the same fails that check.

## Second look: 2026-12-27

Contacts that a person used were still deleted. 18.0 to 19.0, contacts with an
xml id of an app, each used in one way only: 10 of 16 went. Those with a note in the chatter, a
file, an activity, in a field per company, in a reference field, as author of a mail, as follower,
linked from another shipped contact, and two that a person had changed and Odoo wrote last:
`write_uid` is only the last one who wrote. The result said "Nobody had changed or used them".

So the question is turned round: a record stays when in doubt.

1. **Every record stays**, whoever changed or uses it, except the two kinds below. The demo ones
   stay as well: the backup had them.
2. **Set-up** (`SETUP` in `oom_keep`: states of a country, ways to pay, mail and SMS templates,
   activity types, filters, export templates, dashboards, menus and pages of the website) goes when
   no person was the last to change it and nothing refers to it. What counts: a foreign key, a
   many2many, a reference field, a value per company, a property that takes such records, and a
   message, file or activity a person made.
3. **The program itself** (`PROGRAM`) goes as before. Number series and files stay.

- What OpenUpgrade deletes by name (`delete_records_safely_by_xml_id`) goes, unless a person changed
  or uses it; a contact stays. The locations above a warehouse go: 19.0 has none. So does the
  template user, whose place a group takes in 19.0, unless it is active.
- An app that is left out (`uninstall_script` in `runner/fixes.py`) leaves the same records.
- What goes is named on the result set-up included, which was not named before.
  The sentence says only what was measured: Odoo itself was the last to write on them.

`tests/integration/test_docker_keep.py` has each way by itself. Left: set-up a person changed,
Odoo wrote last, and nothing refers to. It goes, and is named.
