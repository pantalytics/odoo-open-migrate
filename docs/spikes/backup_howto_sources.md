# How do I make a backup? Where each step comes from

Checked 2026-12-21 against each host's own documentation, read with a web
fetch on that day. The words on screen are in
`odoo_open_migrate/server/web/help.js`. A step no doc confirms is left out.

## Odoo.sh

Source: https://www.odoo.com/documentation/19.0/administration/odoo_sh/getting_started/branches.html#backups
(also read the 17.0 page: same text).

- Confirmed: "The Backups tab lists the available backups to download and
  restore". Archives come from "the Odoo.sh Backups tab (using the (Download
  Options) button)".
- Confirmed: "Each backup includes the database dump, the filestore
  (attachments and binary fields), logs, and sessions."
- Confirmed: production has automatic and manual backups, staging manual
  only, development none.
- Not confirmed: the options inside the Download Options dialog (with or
  without filestore, testing or exact dump). The screen does not name them;
  it says each backup holds the filestore.
- "Open your project on odoo.sh and pick the production branch" is the
  page's own structure (Branches, then the branch's tabs), not a quoted step.

## Odoo Online

Source: https://www.odoo.com/documentation/19.0/administration/odoo_online.html#download-a-backup

- Confirmed: the database manager is https://www.odoo.com/my/databases;
  select a database and click Manage; Download Backup gives a ZIP file with a
  database backup.
- Confirmed: when Download Backup is disabled, the database is too large for
  the database manager; contact Odoo Support for another way.
- Not confirmed by Odoo: anything about versions. The line "We can only
  upgrade a database on a main version such as 17.0, not an in-between one"
  is ours: this engine refuses an intermediate (saas) series with
  `saas_series` (`odoo_open_migrate/check.py`). A community forum answer
  (odoo.com forum, "how to restore odoo online test database dump to on
  premise odoo community edition") says the same of 17.1 or 17.2 dumps.
- Not confirmed: that the zip holds the filestore. The doc says "a database
  backup"; the screen does not claim more for Odoo Online.

## Cloudpepper

Source: https://docs.cloudpepper.io/en/article/download-odoo-backups-database-files-ihra8a/

- Confirmed: open the Backups page or an instance's Backups tab, "Locate the
  backup you want to download, then click Options and select Download."
- Confirmed: the download "contains both your database and filestore."
- Not confirmed: the file layout (Odoo's own zip with `dump.sql`,
  `filestore/`, `manifest.json`). The article only describes a pg_dump
  custom-format file for backups rebuilt from S3, GCS or Azure. If a
  Cloudpepper download is not Odoo's zip, the upload refuses it with its
  named reason.

Also read: https://docs.cloudpepper.io/en/article/migrate-a-large-odoo-instance-5gb-rafznz/
says "If your backup file is over 5GB, it is too large to upload in the
Cloudpepper Backups section." That limit is on uploads into Cloudpepper and
says nothing about downloads, so the screen does not mention it.
