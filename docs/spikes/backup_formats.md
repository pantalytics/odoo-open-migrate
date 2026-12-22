# Spike: what a host's backup download contains

Question: `backup.py` read only zips with `manifest.json` and said that
Cloudpepper's and Odoo.sh's downloads are the same format as Odoo's database
manager. Is that true?

**Answer, 2026-12-21: not for Cloudpepper.** Its download has no
manifest.json. Odoo.sh is not measured; its docs do not say.

## Odoo's database manager (source read)

`odoo/service/db.py` on the 19.0 branch
(https://raw.githubusercontent.com/odoo/odoo/19.0/odoo/service/db.py, read
2026-12-21):

- `dump_db_manifest(cr)` (lines 267-281): `odoo_dump`, `db_name`,
  `version`, `version_info`, `major_version`, `pg_version`, and `modules`
  from `SELECT name, latest_version FROM ir_module_module WHERE state =
  'installed'`. The dump path below reads the same rows.
- `dump_db(db_name, stream, backup_format='zip', with_filestore=True)`
  (lines 283-309): for `zip` it copies the filestore to `filestore/`, writes
  `manifest.json`, runs `pg_dump --no-owner --file=dump.sql` (plain SQL, no
  `-F`), and zips the folder.
- `restore_db` (from line 335) extracts only `dump.sql` and `filestore/`
  ("only extract known members!") and does not read the manifest. A zip
  without one restores in Odoo itself.

## Cloudpepper (measured)

Measured on 2026-12-21 by the maintainer: a real Cloudpepper backup download of an
**Odoo 19.0 Community** database. The zip held `dump.sql` (plain SQL) and
`filestore/`, and **no manifest.json**. The `ir_module_module` table in it
has columns beyond Odoo's own, so its COPY header cannot be read by
position. Cloudpepper's format was **not measured on an Enterprise
database**; the Enterprise test (`web_enterprise` installed) is built the
same way and assumes the format does not change with the edition.

No customer data from that download is in this repository; the test fixture
(`tests/test_backup_dump.py`) is written by hand with made-up rows.

### A setting PostgreSQL 16 does not know (measured 2026-12-22)

A Cloudpepper download of an almost empty **Odoo 18.0 Community** database
passed the check after upload and then stopped in the restore:
`unrecognized configuration parameter "transaction_timeout"`. Its dump.sql
had `SET transaction_timeout = 0;`, a setting from PostgreSQL 17 on, while
its header said server and pg_dump 16.16. A stock pg_dump 16.16
(`postgres:16`) does not write that line; where it came from is not known.

`dumpguard.py` now takes exactly that line out. 0 means no limit, which is
the default. Any other value still stops the restore. With the line out the
same zip went 18.0 to 19.0, checks 1 to 8 passed and the result restored.

## Odoo.sh (docs read, not measured)

https://www.odoo.com/documentation/19.0/administration/odoo_sh/getting_started/branches.html,
section Backups, read 2026-12-21:

- "Each backup includes the database dump, the filestore (attachments and
  binary fields), logs, and sessions."
- Import Database "accepts database archives from: the standard Odoo
  database manager ..., the Odoo Online databases manager, the Odoo.sh
  Backups tab (using the (Download Options) button), the Odoo.sh Builds
  view (by clicking Download DB dump)".

The page does not name the files in the zip, and does not say whether it
carries manifest.json. No real Odoo.sh download was available here, so
this is **not measured**. Either shape is read now, so it does not block.

## What the engine does with it

Manifest present: read as before. Manifest absent and `dump.sql` present
(`odoo_open_migrate/backup_dump.py`):

1. `dump.sql` is opened from the zip as a stream and read line by line with
   a line cap of 8 MiB. Lines outside the module table are skipped however
   long they are (an `ir_attachment` row with `db_datas` can be large).
2. A dump starting with `PGDMP` (pg_dump's custom format) is refused with
   `dump_custom_format`.
3. The first `COPY public.ir_module_module (...) FROM stdin;` line gives the
   columns by name; `name`, `state` and `latest_version` must be there.
4. Rows are COPY text format: tab separated, `\N` is NULL, backslash
   escapes (`\t`, `\n`, `\\`, octal, `\xHH`). Rows with `state = installed`
   give `modules = {name: latest_version}`; names follow the same rule as
   the manifest's, at most 5000.
5. Reading stops at the block's `\.` line. `base`'s `latest_version`
   (`19.0.1.3`) gives the series as the manifest's version would; the
   edition is Enterprise when `web_enterprise` is installed.

Refusals: no module table is `no_manifest`; no installed base with a
readable version is `version_unknown`; nothing installed is `no_modules`;
a damaged, cut off, non-UTF-8 or over-long table is `dump_unreadable`.
