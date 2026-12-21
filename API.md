# odoo-open-migrate: the contract

What the platform (`pantalytics/odoo-mcp-pro-admin`) may call, and what it
gets back. This file is the only thing the two repositories share; neither
imports the other. A change here is a change in both, in the same week.

Status per part: **built** means in this repository with tests;
**planned** means agreed shape, not built yet. The platform must not call a
planned route.

## Where it runs

One worker server per job, made by the platform when an upgrade starts and
destroyed when it ends, whatever the outcome. The worker holds no platform
credential and no agent token. It gets, per job, two signed one-use links:
one to fetch the backup zip from the customer's server, one to push the
result back as a new backup. Its disk goes with the server.

## The input: an Odoo backup zip

Odoo's own format, as the Database Manager's Backup (zip, includes
filestore) writes it, and as Cloudpepper and Odoo.sh hand it out:
`dump.sql`, `filestore/`, `manifest.json` at the top of the zip. The
manifest's `version` / `major_version` say the series; `modules` lists every
installed module. Nothing else is read before the upgrade starts.

## Command line (built)

```
python -m odoo_open_migrate check <backup.zip> [--json]
```

Exit 0: ready. Exit 1: read, but not ready (the path or a stop says why).
Exit 2: refused, the zip is not an Odoo backup.

`--json` answers:

```json
{
  "source": "16.0",
  "target": "19.0",
  "edition": "community",
  "path": "not_yet",
  "ready": false,
  "stops": [{"reason": "no_filestore", "detail": "the zip has no filestore folder"}],
  "not_covered": [
    {"module": "l10n_nl", "hop": "16.0 to 17.0", "status": "not analysed", "note": ""}
  ],
  "modules": [
    {"module": "account", "covered": true,
     "steps": [{"hop": "16.0 to 17.0", "as": "account", "status": "Done", "note": ""}]}
  ],
  "tables": [
    {"hop": "16.0 to 17.0", "source_url": "https://raw.githubusercontent.com/OCA/OpenUpgrade/<commit>/docsource/modules160-170.rst",
     "commit": "<40 hex>", "fetched": "2026-12-17"}
  ]
}
```

A refused zip answers `{"refused": "<reason>", "detail": "<sentence>"}`.

### Paths

| `path` | Meaning | Ready |
|---|---|---|
| `same_version` | Already on the target major. Nothing to upgrade | yes |
| `openupgrade` | Community 16 to 18; OpenUpgrade covers every installed module on every hop (`Done` or `Nothing to do`) | yes |
| `not_yet` | Community 16 to 18; at least one module is not covered. `not_covered` names each with its first gap | no |
| `odoo_upgrade_service` | Enterprise 16 to 18. Odoo's service upgrades Odoo's modules; whether the subscription is valid only Odoo can say | yes |
| `too_new` | Newer than the target, or a SaaS series above it (`saas~19.2`). Odoo has no downgrade | no |
| `too_old` | Below 16.0 | no |
| `saas_series` | An Odoo Online series between two majors (`saas~17.2`) | no |

Per module and hop the status is OpenUpgrade's word (`Done`,
`Nothing to do`), `not analysed` (the row is there and empty), or `unknown`
(the module is not on OpenUpgrade's list: the customer's own, a third
party's, or an Enterprise module). A module OpenUpgrade merged or renamed
("Merged into account.") is followed under its new name on the next hop.

### Refusals and stops

Each is a fixed word. The platform branches on the word and shows the
sentence beside it.

| Reason | When | Where |
|---|---|---|
| `not_a_zip` | The file is not a zip | refused (exit 2) |
| `no_manifest` | No `manifest.json` at the top | refused |
| `no_dump` | No `dump.sql` at the top (a `.dump` custom-format backup is not this format) | refused |
| `manifest_unreadable` | `manifest.json` is not a JSON object | refused |
| `no_modules` | The manifest lists no installed modules | refused |
| `version_unknown` | The manifest names no version we can read | refused |
| `no_filestore` | No `filestore/` folder: attachments and images would not come | stop (exit 1) |

## Worker HTTP API (planned)

The worker listens on HTTPS only, with a key and a self-signed certificate
the platform makes for it and pins, the same way as the hosting agent. Every
route but `/health` wants `Authorization: Bearer <MIGRATE_TOKEN>`, compared
in constant time; no token at startup is a startup error. One job per
worker.

### `GET /health`

`200 {"ok": true, "version": "<package version>"}`.

### `POST /jobs`

```json
{
  "source_url": "<signed one-use link to the backup zip>",
  "result_url": "<signed one-use link to put the upgraded zip>",
  "edition": "community" | "enterprise",
  "target": "19.0",
  "aim": "test" | "production"
}
```

`edition` is the edition the platform expects. The worker checks it against
the zip and refuses a change; it never converts one into the other. `aim` is
Odoo's word for an Enterprise request (`test` is neutralized by Odoo and may
be repeated; `production` reuses a successful test of at most 5 days). For
Community it only labels the report.

`202 {"job": "<id>"}`. A second job on the same worker is `409 busy`.
A body that does not fit is `422` with the field.

### `GET /jobs/{id}`

```json
{
  "job": "<id>",
  "state": "fetching" | "checking" | "upgrading" | "packing" | "pushing" | "done" | "failed",
  "hop": "17.0 to 18.0",
  "started_at": "<UTC ISO 8601>",
  "finished_at": null,
  "reason": null,
  "detail": null
}
```

On `failed`, `reason` is one of the words below and `detail` one sentence
naming the step that failed. Nothing is pushed on a failure.

### `GET /jobs/{id}/report`

Once `done` or `failed`: the check above, then per hop its exit, its time
in seconds and the error lines of its log (redacted: no database content),
the row counts of the key tables (partners, companies, accounts, taxes,
journal entries and lines, sale orders, stock moves, attachments) before
and after, and the result's size and SHA-256.

### Job refusals and failures

Everything under "Refusals and stops", plus:

| Reason | When |
|---|---|
| `too_new`, `too_old`, `saas_series`, `not_yet` | The check's path is not a ready one (`not_yet` carries `not_covered`) |
| `edition_change` | `edition` in the request is not the zip's |
| `fetch_failed` | The source link did not give a zip (expired, used, wrong size) |
| `restore_failed` | The dump did not load into the worker's PostgreSQL |
| `hop_failed` | An OpenUpgrade hop exited non-zero; `hop` says which |
| `no_subscription_code` | Enterprise database without `database.enterprise_code` in `ir_config_parameter`; Odoo's service would refuse it |
| `odoo_refused` | Odoo's upgrade service did not accept the request (subscription, contract, or its own error, quoted) |
| `odoo_failed` | Odoo's upgrade service accepted the request and reported a failed upgrade |
| `push_failed` | The result link refused the upgraded zip |

### What the worker never does

- Store or log the subscription code. It is read from the database itself
  when Odoo's script asks for it, and never sent to the platform.
- Send anything anywhere but the two links and, for Enterprise, Odoo's
  upgrade platform (`upgrade.odoo.com`), which Odoo's own script talks to.
- Keep anything once the server is destroyed.
