# CLAUDE.md -- Instructions for Claude Code

## What this repo is

**odoo-open-migrate** -- the migration engine: an Odoo backup zip in (Odoo's
own format: `dump.sql`, `filestore/`, `manifest.json`), the same database out,
upgraded to the target Odoo major (19.0 today), in the edition it had.

- **Community** is upgraded with OCA OpenUpgrade, one major per hop
  (16 to 17 to 18 to 19), and only when OpenUpgrade covers every installed
  module on every hop. Otherwise the check says "not yet" and names the
  module and the hop.
- **Enterprise** goes through Odoo's own upgrade service with the database's
  own subscription code: a `test` request for the try-out, a `production`
  request at the switch.
- **The edition never changes.** No Enterprise to Community (Odoo has no
  downgrade); Community to Enterprise is not this engine's job.

It runs on a throwaway worker server, one per job, and holds no credential
but the two signed links it is given (where to fetch the zip, where to put
the result).

Licence: AGPL-3.0. This is a **public** repository.

## The open-core rule

This repository imports **nothing** from `pantalytics/odoo-mcp-pro-admin`
(the platform that orchestrates it), and nothing from there is copied in.
The platform talks to it only through the contract in [API.md](API.md).
A change to that contract is a change in both repositories: update API.md
in the same pull request, and say in it which platform change follows.

## Public repository: what never goes in

No customer names, databases, hostnames, addresses, subscription codes,
secrets or other PII. Not in code, tests, docs, commit messages or issues.
Tests use Odoo's demo data and small hand-written manifests only. Spikes
write down what ran and what came out, on demo data.

## Layout

| Path | What |
|---|---|
| `odoo_open_migrate/backup.py` | Reads a backup zip's `manifest.json`: version, edition, installed modules; refuses a zip that is not Odoo's with a fixed reason |
| `odoo_open_migrate/coverage.py` | Parses OpenUpgrade's per-hop coverage pages and loads the shipped tables |
| `odoo_open_migrate/check.py` | The path to the target (`same_version`, `openupgrade`, `not_yet`, `odoo_upgrade_service`, `too_new`, `too_old`, `saas_series`) and a verdict per module per hop |
| `odoo_open_migrate/pipeline.py` | The orchestration: upload, target, code per app, the run in a thread, pause on a failed hop, the agent's proposal, approve and rerun from the hop's snapshot, pack |
| `odoo_open_migrate/stops.py` | Why a readable backup still stops (`enterprise_not_yet`, ...) and the error in a few words |
| `odoo_open_migrate/runner/fake.py` | `FakeRunner` and `FakeAgent`, for tests and `serve --fake` |
| `odoo_open_migrate/server/api.py` | FastAPI: `/api`, `/mcp` and the screens at `/`; bearer auth when `MIGRATE_TOKEN` is set |
| `odoo_open_migrate/server/mcp.py` | The `migrate_*` MCP tools, the same pipeline calls |
| `odoo_open_migrate/server/web/` | The tool: six screens, vanilla JS, brand.pantalytics.com Product UI, Murecho self-hosted (OFL) |
| `odoo_open_migrate/data/<from>-<to>.json` | OpenUpgrade's coverage per hop, with the URL and commit it was read from and the date |
| `scripts/fetch_coverage.py` | Refreshes those tables from OCA/OpenUpgrade. Run by hand, commit the result; nothing fetches at run time |
| `docs/spikes/` | Measured answers to questions the design depends on, each with what ran |

## Checks

```bash
pip install -e ".[dev]"
ruff format --check . && ruff check .
pytest -q
python -m odoo_open_migrate check <backup.zip> [--json]
python -m odoo_open_migrate serve --fake   # the screens on http://127.0.0.1:8070, no Docker
```

CI (`.github/workflows/ci.yml`) runs the same on Python 3.12.

## Rules

- English for code, commits and docs.
- No em-dashes in user-facing text (CLI output, API reasons, README).
- Max 500 lines per Python file. Split a module before it grows past that.
- ruff, the configuration in `pyproject.toml`.
- **No fallbacks.** A zip that cannot be read, a version we do not know, a
  module nobody analysed: each is a named reason, never a guess.
- **A design that depends on behaviour nobody measured is a spike first.**
  Write the spike in `docs/spikes/`, with exactly what ran and what came out.
- Refusals are fixed words (`no_manifest`, `no_dump`, ...) the platform can
  branch on; the sentence beside them is for people.
