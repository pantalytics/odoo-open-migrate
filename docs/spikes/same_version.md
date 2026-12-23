# Spike: a Community backup that is on 19.0 already

2026-12-23. Question: must a job for such a backup still restore, load and pack the database, or
can it hand the checked backup on as it came in?

**It restores, loads and packs.** What the backup as it came in cannot give:

- An app the person leaves out is still installed in it. Taking it off needs the database.
- An app with newer code needs its update to run (`--update=<app>`), or its new fields have no
  column. That the code loads at all is only known once Odoo loaded it.
- A download without `manifest.json` (Cloudpepper's, [backup_formats.md](backup_formats.md)) comes
  out with one.
- Its crons and mail servers are on. The result of a test run has them off, as on every route.

The price is small: 26 s for the filled backup below, 3 s of it the step itself.

## `--update=all` or only the apps

Only the apps not from Odoo, and only those with code. Measured on a 19.0 database with a standard
view (`base.view_partner_tree`) and a mail template (`sale.email_template_edi_sale`) changed by
hand:

| What ran | Seconds | The view | The mail template |
|---|---|---|---|
| The job: `--update=x_note` | 17, uninstalling another app included | as the person left it | as the person left it |
| `--update=all` | 49 | back to Odoo's own | as the person left it (`noupdate`) |

No check would have said so: check 1 counts records. A version hop has no choice, since the views
of the new version are other views. Here nothing asks for it.

## Left-out apps go before the new code is there

The first run had the new code of `x_note` on the addons path while `x_gone` was uninstalled. It
stopped: `column res_partner.x_more does not exist`, a field of the new code without its column
yet. So an app left out is uninstalled with Odoo's own code only, as before a hop. Odoo then logs
`Some modules are not loaded` for the other apps; check 7 counts that as a warning in that part of
the log and as an error in the load after it.

Odoo also starts, with exit 0, on a database with an installed app whose code is missing, and only
logs it. The step looks first and stops with `no code for: <app>`.

## What ran

```
python scripts/make_test_zip.py filled-19.zip 19.0
OOM_DOCKER=1 OOM_MEASURE_UPDATE_ALL=1 OOM_SAME_VERSION_ZIP=filled-19.zip \
  pytest -m docker -s tests/integration/test_docker_same_version.py
```

`odoo:19.0`, demo data only. Checks 1 to 8 passed on both backups. The filled one: 97 apps, 232
models counted, 43 account months, 20 open balances, 44 stock quantities, 8 attachments, all equal,
and the same list of apps with the same versions in the result's manifest. On the other the
record's text in the app's old field was still there after the update.

Not measured: a customer's database, and one from an older 19.0 build than the image.

Written by Rutger's AI agent (Pantalytics), not reviewed by a human.
