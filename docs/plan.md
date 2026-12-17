# Plan: the migrate factory

Status: design, 2026-12-17. Nothing built yet.

## Goal

A factory with one door. You put in an Odoo backup zip and say which version
you want out. A zip for that version comes out, with a report of what came
along and what did not. No screens, no accounts, no state kept after a job.

Who calls it: the hosting platform (odoo-mcp-pro-admin), when a customer moves
an older Odoo onto our hosting (`docs/plans/migrate-in.md` there, section 2,
today answered with "upgrade first"). Anyone else may run it too: AGPL-3.0, it
imports nothing from the platform.

## The order

One job is one order. Everything the factory needs is in it, as links:

| Field | Meaning |
|---|---|
| `source` | Link to the input zip: Odoo's own backup format (`dump.sql`, `filestore/`, `manifest.json`) |
| `target` | The version that must come out, e.g. `19.0` |
| `result` | Link the output zip is written to (pre-signed upload) |
| `report` | Link the report is written to |
| `addons` | Optional: git repositories for the custom and OCA modules the database has installed, one branch per version hop |
| `enterprise` | Only for Enterprise: the customer's subscription code, for Odoo's upgrade service |

The factory talks to these links and to nothing else (plus OpenUpgrade's and
Odoo's code, and for Enterprise Odoo's upgrade service).

## What happens inside

1. **Check.** Read the manifest and the module list. Same edition in and out.
   Every installed module is sorted: Odoo core, Enterprise, OCA or custom (from
   `addons`), or unknown. Unknown modules stop the job before any work, with
   the list in the report. A check alone (no `result`) is a valid order: it
   answers "can this move?" in seconds.
2. **Upgrade, one major per hop.** Community: OpenUpgrade per hop (17 to 18,
   18 to 19). Enterprise: Odoo's upgrade service, once, to `target`.
3. **Pack.** Odoo's backup zip again, for `target`, written to `result`.
4. **Report.** Per hop: duration, modules upgraded, modules dropped, warnings
   from the upgrade log.

Each job runs on a throwaway server that is removed afterwards.

## Done for v1

- Community only, 16, 17 or 18 in, 19 out.
- Proof, not "works": the zip of our own Odoo goes in, the zip that comes out
  is imported by the hosting agent (`hosting_agent/imports.py`, which refuses
  anything not 19 Community) and `/web/login` answers. Same for a demo
  database per start version, in a test that runs locally.
- A check-only order answers with the module list and a yes or no.

Enterprise comes after v1.

## Open, with the default taken

- Enterprise: we drive Odoo's upgrade service with the customer's
  subscription (this README), not "the customer upgrades first" (migrate-in.md
  says the latter; to be brought in line there).
- Interface: a small HTTP API (`POST /jobs`, `GET /jobs/{id}`) plus the same
  thing as a command line, so a job can run without a server around it.
