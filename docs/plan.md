# Plan: the migrate factory

Status: design, 2026-12-17. Nothing built yet. Evidence behind every choice:
[research.md](research.md).

## Goal

A factory with one door. You put in an Odoo backup zip and say which version
you want out. A zip for that version comes out, with a report of what came
along. It does not have to be right in one go: an AI agent reads what breaks
halfway, fixes it and runs on. Open source (AGPL-3.0), with an HTTP API and an
MCP server of its own, which MCP Pro forwards so a member drives it from the
same connector as their Odoo.

Why us: OCU sells zip in, zip out for €99 and stops at custom code; agencies
charge $5k to 20k by hand. Nobody runs the database upgrade and the module
port in one loop with an agent fixing errors, and nothing open source wraps
OpenUpgrade with an API or MCP (research.md, section 4).

## Engines

- **Community: OCA OpenUpgrade**, one major per hop (16 to 17, 17 to 18,
  18 to 19). Core apps are covered in every hop; localisations are not
  (l10n_nl in no hop), and 20 has not started.
- **Enterprise: not in v1.** Odoo's scripts are private and its service needs
  the customer's own subscription code; the agreement names only the customer
  or an Odoo Partner as the one who submits. A later version can drive
  Odoo's own CLI with the customer's code, if we may as a partner.
- Building blocks we may use: Odoo's source, `upgrade-util` (LGPL),
  `openupgradelib`, `odoo-module-migrator`, `oca-port` (AGPL).

## Two servers: the old Odoo and the new one, side by side

Each job gets two throwaway servers: the old version with the customer's zip
restored and running, and the new version. Two routes move the data across,
and the agent may use both in one job:

1. **In place (default).** OpenUpgrade carries the database hop by hop onto
   the new server. Keeps everything: ids, history, chatter, posted entries,
   sequences, reconciliations.
2. **Copy across (fallback).** Scripts plus the agent read records from the
   old Odoo over its API and write them into a fresh database on the new one,
   matched by external id. Works for any version gap and edition, and leaves
   legacy clutter behind, but loses what an API cannot carry cleanly: posted
   accounting with its hashes and reconciliations, mail history, record ids.
   For the models in-place cannot do (a module with no upgrade path), or a
   fresh start (master data and open items only) if the customer chooses it.

The old server stays up as the **reference**: after the run the agent
compares old and new (record counts per model, trial balance, stock value,
open invoices) and the report shows the differences. That check is the proof
the zip is right, not the fact that it installed.

The new zip is exported from the new server at the end.

## The order

| Field | Meaning |
|---|---|
| `source` | Link to the input zip, Odoo's backup format (`dump.sql`, `filestore/`, `manifest.json`) |
| `target` | Version to come out, e.g. `19.0` |
| `result`, `report` | Links the output zip and the report are written to |
| `addons` | Optional: git repositories for OCA and custom modules |
| `mode` | `test` (neutralized: no mail, no crons) or `production` (replays a passed test's fixes) |

The factory talks to these links and nothing else, and runs each job on its
two throwaway servers (Hetzner, the same OpenTofu module our hosting uses).

## A job, step by step

1. **Check.** Read the manifest and modules. Sort each module (below). Answer
   in seconds what can come, what needs a port, what cannot come. A check
   alone is a valid order.
2. **Modules.** Get or make a target-version build of every non-core module.
3. **Hops.** Per hop: restore the last good snapshot, run OpenUpgrade with the
   job's fixes, snapshot again.
4. **Pack and report.** Odoo's zip for `target`; per hop the modules, fixes,
   warnings and time.

## When it breaks: the agent fixes and runs on

A failure does not end the job. The job stops at `needs_fix` with the error,
the log around it and the hop it was in. The agent (ours, or any MCP client)
then uses the job's tools:

- read the log and query the working copy (read-only SQL),
- add a fix: a pre or post script for this hop (SQL or `openupgradelib`), a
  module mapping, a module to drop before the hop, a branch for a module,
- rerun the hop from its last snapshot.

Every fix is kept on the job as a **recipe**. A production run replays the
recipe of a passed test run, as Odoo does with its own test and production
upgrades. Fixes that are general (a missing l10n_nl script) are offered back
upstream to OpenUpgrade. A job gives up after a fixed number of tries per hop
and says what is left.

## Custom and third-party modules

Per installed module:

1. **Core:** OpenUpgrade. A blank in that hop's coverage is a risk the check
   names before the run.
2. **OCA:** PyPI `odoo-addon-<name>` gives repo and series. Target exists:
   use it, its own `migrations/` move the data. Missing: renamed or merged
   (`apriori.py`), an open port PR, else port it like custom code.
3. **Apps store:** the customer supplies the target-version zip (paid modules
   cannot be fetched). None: port it like custom code, with the licence
   flagged.
4. **Custom:** `odoo-module-migrator` hop by hop, then the agent fixes install
   and test errors and writes the module's own `migrations/` scripts.
5. **Gate for every ported module:** install with `--test-enable`, then an
   upgrade with the customer's data, then a log scan. Fails after the tries:
   the member decides to drop the module or get a person on it.

The ported code goes back to the customer as a branch in their own repository;
the factory keeps nothing.

## MCP

The factory serves `/mcp` itself (stateless streamable HTTP, like the vault
service), so it works with any MCP client without MCP Pro. Tools, one family:
`migrate_check`, `migrate_job_start`, `migrate_job_get`, `migrate_log_read`,
`migrate_sql_query`, `migrate_fix_add`, `migrate_hop_retry`,
`migrate_module_port`, `migrate_result_get`.

In MCP Pro: forwarded on the one `/mcp`, the way `vault_proxy.py` forwards the
`vault_*` tools. `hosting_migrate_check` (admin) moves from "upgrade first" to
"we upgrade it", and the result zip goes into `hosting_backup_upload`.

## Done for v1

- Community 16, 17 or 18 in, 19 out, test and production mode.
- The agent loop works: a job that fails on a hop is fixed through the MCP
  tools and finishes. Proof: a passing test that breaks a hop on purpose.
- Proof on real data: the zip of our own Odoo goes in, the comparison with the
  old server shows no unexplained difference, the hosting agent imports the
  result and `/web/login` answers. Same for a demo database per
  start version, in a local test.
- l10n_nl comes along (the gap every Dutch customer hits).
- Custom modules: one real custom module of ours ported and gated.
- MCP Pro lists and forwards the `migrate_*` tools.

Not in v1: Enterprise, 20, fetching modules from the Apps store.

## Open, with the default taken

- Enterprise by Odoo's CLI on the customer's code: only if Pantalytics may
  submit as an Odoo Partner; default later.
- Who runs the agent: default the member's own AI through MCP; a built-in
  agent on our own OpenRouter key comes later for unattended runs.
- Pricing: default free and open source; the paid part is MCP Pro and hosting.
