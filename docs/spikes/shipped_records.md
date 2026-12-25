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

## What was chosen

`oom_keep` takes the place of the one function that deletes. A record stays when

1. a person made or changed it (`create_uid` or `write_uid` is not Odoo's own user), or
2. a row that no module shipped refers to it, through a foreign key or a many2many table.
   Followers, messages and settings of a user do not count: Odoo writes those beside every record.

It then only loses its xml id, so the next hop does not look at it again. Screens, menus, rights
and the other parts of the program itself always go.

- `noupdate` on every xml id before the hop would also keep them, and with them every screen and
  right the new version dropped. Not taken.
- The contact persons of a demo company that a person reused go when nobody changed or used them.
  They are Odoo's demo people. They are named on the result.

What still goes is named on the result by check 13: how many of each model, with their names.
A record of an app that a person changed and that is gone all the same fails that check.
