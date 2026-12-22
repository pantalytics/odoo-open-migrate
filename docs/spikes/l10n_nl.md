# Spike: OpenUpgrade carries `l10n_nl` from 16.0 to 19.0

Question (design, pantalytics/odoo-mcp-pro-admin#887): OpenUpgrade's coverage
pages leave `l10n_nl` empty ("not analysed") on every hop from 16 to 19. Does a
Community 16.0 database with the Dutch localization survive the three hops?

**Answer, measured 2026-12-17: yes, on a demo database.** All three hops
exited 0, the Dutch chart and taxes are still the company's on 19.0, and a
posted invoice with 21% VAT comes through with the same total. One thing does
not come along visibly: the **KvK and OIN numbers on contacts** (see
"Findings"). So `l10n_nl` is not a blocker, but "not analysed" stays the
honest status in the check until the KvK point is handled.

**Correction, 2026-12-22: the VAT return does not survive.** This spike did
not compare it. On 18.0 to 19.0 every box ends up empty, in the Netherlands
and in Belgium: [tax_tags_19.md](tax_tags_19.md). Until that is repaired, "not
a blocker" above does not hold for a company that files VAT returns.

## What ran

`docs/spikes/l10n_nl.sh <workdir>` on one machine (4 vCPU, 15 GB), Docker
29.9, every `docker run` behind one lock, containers named `spmig-*` and
removed at the end.

| Piece | Version |
|---|---|
| Odoo 16.0 | `odoo@sha256:0f36a5002a20...` (official image) |
| Odoo 17.0 | `odoo@sha256:8779f8157ddc...` |
| Odoo 18.0 | `odoo@sha256:e8a19805ceb3...` |
| Odoo 19.0 | `odoo@sha256:0b0bac1f55c6...` |
| PostgreSQL | `postgres:16` (`sha256:a58e0deb74f7...`) |
| OpenUpgrade 17.0 | `648a8d35620bcb7ebd306f77dee480de23c1330f` (2026-12-11) |
| OpenUpgrade 18.0 | `bf729ea9fa4c432ec629c2a1435e227fd1073d1a` (2026-12-12) |
| OpenUpgrade 19.0 | `cdd4856eab54c5b7d237e722c6cd30a43175dbf3` (2026-12-15) |
| openupgradelib | `3d0e6e0435ba1cca74a4003b15c3f16c382c122b` (master, 2026-12-11), on `PYTHONPATH` |

Steps:

1. Odoo 16.0: `-i base` with demo data, then the main company's partner set to
   the Netherlands, then `-i account,sale_management,stock,l10n_nl`. The
   company got `l10n_nl.l10nnl_chart_template`.
2. In `odoo shell` on 16.0: a contact "Spike BV" (country NL, `l10n_nl_kvk`
   `12345678`, `l10n_nl_oin` a 20-digit test number) and a customer invoice
   for it, 2 x 100 with the sale tax "Verkopen/omzet hoog" (21%), posted:
   total 242.00.
3. Per hop, on the image of the target series, with that branch's
   OpenUpgrade on the addons path:

   ```
   odoo -d spmig --addons-path=<odoo>/addons,<OpenUpgrade> \
        --upgrade-path=<OpenUpgrade>/openupgrade_scripts/scripts \
        --update=all --load=base,web,openupgrade_framework --stop-after-init
   ```

   Before each hop the filestore is handed to that image's `odoo` user (below).
4. After each hop: row counts from PostgreSQL. After 19.0: the invoice, its
   tax and the company's chart read back through the ORM in `odoo shell`.

## What came out

| | 16.0 before | after 17.0 | after 18.0 | after 19.0 |
|---|---|---|---|---|
| Hop exit | | 0 | 0 | 0 |
| Hop time | | 88 s | 59 s | 101 s |
| `l10n_nl` | installed 16.0.3.3 | 17.0.3.4 | 18.0.3.4 | 19.0.3.4 |
| Installed modules | 61 | 59 | 65 | 68 |
| `res_partner` | 44 | 20 | 20 | 20 |
| Partners without an xml id | 1 | 1 | 1 | 1 |
| `account_account` | 710 | 710 | 710 | 710 |
| `account_tax` | 90 | 90 | 90 | 90 |
| `account_move` / lines | 31 / 77 | 31 / 77 | 31 / 77 | 31 / 77 |
| `sale_order` | 24 | 24 | 24 | 24 |
| `stock_move` | 50 | 50 | 50 | 50 |
| `ir_attachment` | 441 | 672 | 709 | 733 |
| Spike BV's invoice | posted, 242.00 | posted, 242.00 | posted, 242.00 | posted, 242.00 |

On 19.0 through the ORM: the invoice `INV/2026/00005` is posted, 242.0, tax
"Verkopen/omzet hoog"; `res.company.chart_template` is `nl`, country `NL`;
45 taxes on the main company. No module was left `to upgrade`, `to install`
or `to remove`.

The whole run, setup included, took about seven minutes.

## Findings

1. **`l10n_nl` itself needs nothing.** OpenUpgrade ships an
   `upgrade_analysis.txt` for it on 17.0, 18.0 and 19.0 and no migration
   script; the hops ran clean for it. The 16 to 17 analysis deletes every
   chart template record (17.0 moved chart templates into Python), and
   `account`'s own OpenUpgrade scripts carried the company to chart `nl`.
2. **KvK and OIN numbers are kept but no longer shown.** 17.0 removed the
   fields `l10n_nl_kvk` and `l10n_nl_oin` (on `res.partner`, `res.company`,
   `res.users`). OpenUpgrade keeps the columns ("Not dropping the column of
   field l10n_nl_kvk of model res.partner") and the values are there on 19.0,
   but no field reads them, and `company_registry` (the standard field on
   19.0) stays empty. A Dutch customer would see their contacts' KvK numbers
   gone. Fix before we call `l10n_nl` covered: copy `l10n_nl_kvk` into
   `company_registry` where that is empty (a post step of ours, and worth
   offering to OpenUpgrade as a 17.0 script for `l10n_nl`). OIN has no
   standard home on 19.0; Peppol's `peppol_endpoint` is the nearest, to be
   decided with an accountant, not guessed.
3. **Demo records are removed, customer records are not.** `res_partner`
   fell from 44 to 20 on the first hop: Odoo removes records whose xml id the
   new version no longer declares, and the removed ones were all demo
   addresses (`base.res_partner_address_*`). The one partner without an xml
   id (Spike BV, the shape of real customer data) stayed. The `bad query:
   DELETE FROM "res_partner"` ERROR lines on every hop are the same cleanup
   failing on demo addresses still used by demo sale orders: logged, not
   fatal. A rehearsal report must compare counts of records without an xml
   id, or it reports a demo cleanup as data loss.
4. **19.0 logs `chart template False unknown (not yet migrated?)` twice**,
   from `account`'s end-migration, for the two demo companies that never had
   a chart. Harmless here; on a customer database it would name a company
   without a chart, which the report should say in words.
5. **The official images do not agree on the `odoo` user.** It is uid 101 on
   16.0 and 17.0 and uid 100 on 18.0 and 19.0. The first run of the 18.0 hop
   failed on `PermissionError: ... /var/lib/odoo/filestore/spmig/42` while
   loading `payment` data. The engine must hand the filestore to the next
   image's user before each hop (the script does `chown -R odoo:odoo`).
6. **`openupgradelib` is not in the images.** It was mounted from a checkout
   of its master branch and put on `PYTHONPATH`; the worker image should pin
   a commit the same way rather than install at run time.

## Not covered by this spike

- Real customer data: more companies, years of entries, reconciled payments,
  VAT returns. Demo data is small and young.
- Enterprise modules (`l10n_nl_reports` and friends): Odoo's service, not
  OpenUpgrade.
- `/web/login` over HTTP on the result, and a backup zip as input and output
  (here the database stayed in one PostgreSQL between hops).
- The Dutch tax report's numbers before and after (19.0 rebuilt its lines:
  the analysis deletes `tax_report_rub_btw_1` and others).
