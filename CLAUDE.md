# CLAUDE.md -- Instructions for Claude Code

## What this repo is

**odoo-open-migrate** -- the migration engine: an Odoo backup zip in (Odoo's
own format: `dump.sql`, `filestore/`, `manifest.json`), the same database out,
upgraded to the target Odoo major (19.0 today), on Odoo Community.

- **One version at a time.** 16 to 19 is 16 to 17, 17 to 18, 18 to 19, each
  with OCA OpenUpgrade, the job's recipe (approved fixes) and a snapshot.
- **Apps not from Odoo** (OCA, a vendor's, the customer's own) need their
  code for the target version. OCA's comes from PyPI; for the rest the
  customer points to a zip or a GitHub repository and we check it. We do
  not port code we do not own.
- **The result is always Community.** An Enterprise backup comes in too
  (16 to 19): its modules are taken off with Community's own code, open apps
  take over what they can, the rest is a separate download
  (docs/enterprise.md). Odoo Enterprise's source is never here: not used,
  not copied, not quoted.
- **When a hop fails** the AI proposes a fix for the recipe; it runs only
  after a person says yes, on the next run, on a copy.

It runs on a throwaway worker server, one per job, and holds no credential
but the two signed links it is given (where to fetch the zip, where to put
the result) and its OIDC client's secret (who may in, API.md "Auth").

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
| `odoo_open_migrate/backup_dump.py` | No manifest.json (Cloudpepper's download): the installed modules streamed out of `dump.sql`'s `ir_module_module` COPY block |
| `odoo_open_migrate/coverage.py` | Parses OpenUpgrade's per-hop coverage pages and its renames to modules that are not Odoo's, and loads the shipped tables |
| `odoo_open_migrate/check.py` | The path to the target (`same_version`, `openupgrade`, `not_yet`, `enterprise_to_community`, `too_new`, `too_old`, `saas_series`) and a verdict per module per hop |
| `odoo_open_migrate/modules.py` | Sorts installed modules: Odoo's own (the target has code for it in Odoo Community's repository) or an app; one Odoo dropped is an app too, OCA (a target release on PyPI) or other; an app a hop renames goes under its new name |
| `odoo_open_migrate/oca.py` | An OCA app's release from PyPI when the run starts: the wheel for the exact version, SHA-256 checked, only `odoo/addons/<module>/` unpacked and verified; `oca_fetch_failed` otherwise |
| `odoo_open_migrate/ourapps.py` | Pantalytics' own open apps in a backup: their code from their public repository (`data/ours.json`) when the target is picked |
| `odoo_open_migrate/themes.py` | Odoo's own website themes (`data/themes.json`): their code from odoo/design-themes at a pinned commit when the run starts |
| `odoo_open_migrate/sources.py` | An app's new code from a zip or a public GitHub repository, checked (manifest read, never run; target version) |
| `odoo_open_migrate/agent.py` | The AI that proposes one fix per failed hop and answers the chat; read-only tools, cost cap per job |
| `odoo_open_migrate/agentsteps.py` | The pipeline's agent steps: its proposal and the chat, with its cost and turns copied onto the saved job |
| `odoo_open_migrate/uploadsteps.py` | The upload (a zip in, read, a job made; at most 3 open jobs a person) and removing a job |
| `odoo_open_migrate/pipeline.py` | The orchestration: upload, target, code per app, the run in a thread, pause on a failed hop, the agent's proposal, approve and rerun from the hop's snapshot, pack |
| `odoo_open_migrate/precheck.py` | The check after upload: dump.sql through the restore's filter as a dry run (no psql, no container); `report.check`, `check_not_passed` |
| `odoo_open_migrate/checksteps.py` | The check after upload in the background: at most 2 at a time, `report.check` busy then ok or the job failed; started on start for a job from before it, again at startup and on retry of `check_timed_out` |
| `odoo_open_migrate/expiry.py` | Every job goes `KEEP_DAYS` (7) after it was last touched, as `delete` removes it; not while running or checked. At startup (`_sweep`) and hourly on one thread (`start_expiry`); the job's `delete_at` |
| `odoo_open_migrate/stops.py` | Why a readable backup still stops (`saas_series`, ...) and the error in a few words |
| `odoo_open_migrate/runner/fake.py` | `FakeRunner` and `FakeAgent`, for tests and `serve --fake` |
| `odoo_open_migrate/serveconf.py` | `serve`'s settings besides who may in: cache folder, image prefix, AI cap, trusted proxies, the image's commit, the source link; a named reason for a value that does not fit |
| `Dockerfile`, `docs/deploy.md`, `.github/workflows/image.yml` | The server as a container on the host's Docker (same-path mounts, socket group), its run line, the image built on main and tags |
| `compose.yaml`, `docs/self-host.md` | The same container for a self-hoster: one password, bound to loopback, Caddy for HTTPS as the profile `https`; the quickstart |
| `odoo_open_migrate/server/api.py` | FastAPI: `/api`, `/mcp` and the screens at `/`; each job route sees only the caller's own jobs |
| `odoo_open_migrate/server/identity.py` | Generic OIDC (Pantalytics configures its Zitadel): discovery, login with PKCE, ID token check, signed cookies, token introspection; `OOM_OIDC_*` settings |
| `odoo_open_migrate/server/gate.py` | Who may in, chosen at startup: OIDC, one password (session or bearer) or local (loopback only); the session cookie and the `/auth/*` routes of OIDC |
| `odoo_open_migrate/server/password.py` | One shared password for a self-hoster (`OOM_PASSWORD`, `_FILE`): its settings, the limit on wrong tries, its `/auth/*` routes, `OOM_API_TOKEN` for the API and MCP |
| `odoo_open_migrate/server/fetch.py` | `migrate_upload(url=...)`: https only, public addresses only (checked per redirect, at most 3, connection pinned to the checked address), `fetch_failed` otherwise |
| `odoo_open_migrate/server/links.py` | Signed links that need no sign-in: one PUT of a backup (`migrate_upload_link`), the result zip for 2 hours (`migrate_handover`); each kind its own key, `/api/links/*` |
| `odoo_open_migrate/server/bucket_upload.py` | A backup the browser sent to an S3 bucket, copied into the job; the filter that keeps link tokens out of the access log |
| `odoo_open_migrate/server/mcp.py` | The `migrate_*` MCP tools, the same pipeline calls |
| `odoo_open_migrate/server/web/` | The tool: six screens and the password sign-in (`signin.html`), vanilla JS, brand.pantalytics.com Product UI, Murecho self-hosted (OFL) |
| `odoo_open_migrate/data/<from>-<to>.json` | OpenUpgrade's coverage per hop, with the URL and commit it was read from and the date |
| `odoo_open_migrate/data/odoo-<series>.json` | The modules of Odoo Community per version, from odoo/odoo's tree, and those its branch dropped since the release; with commit and date. What is Odoo's own is decided by this |
| `scripts/fetch_coverage.py` | Refreshes those tables from OCA/OpenUpgrade and odoo/odoo. Run by hand, commit the result; nothing fetches at run time |
| `scripts/pin_open_apps.py` | Pins the open apps' repositories (`community/repos.json`) to the newest commit of their 19.0 branch |
| `scripts/trial_hop.py` | The only way to run the hop to 20.0 (`hops.TRIAL`), which nobody can pick yet (docs/spikes/hop_19_20.md) |
| `scripts/make_test_zip.py` | Makes a filled 18.0, 17.0, 16.0 or 19.0 Community backup zip (Docker, about three minutes) to try the tool with by hand; the zip is not committed |
| `odoo_open_migrate/hops.py`, `recipe.py`, `job.py` | The hop plan, the fixes, a job as a folder on disk and its states |
| `odoo_open_migrate/fixeffect.py` | What a fix does in one sentence, and the exact text that runs, for the person who says yes |
| `odoo_open_migrate/runsteps.py` | The background run: hops, snapshots, retry and how it resumes, finish, cleanup |
| `odoo_open_migrate/resultsteps.py` | The end of a run: the checks, `needs_review` when one failed, the two results (`test`, `live`) and which one a door gives |
| `odoo_open_migrate/reusesteps.py` | The answers of a finished job given to a newer backup of the same Odoo: target, apps left out, the code itself, approved fixes |
| `odoo_open_migrate/codezip.py` | Code given as a zip, packed again as it was checked, for the handover's `code` link |
| `odoo_open_migrate/runner/dockerbase.py`, `checkouts.py`, `streams.py` | Under the Docker runner: names, images, PostgreSQL; OpenUpgrade per commit in the cache; dump and filestore streamed between zip and containers |
| `odoo_open_migrate/runner/fixes.py`, `logtail.py` | A fix as it goes to the database; the few log lines that leave the worker, values taken out |
| `odoo_open_migrate/runner/readonly.py`, `sqlscan.py` | The guard in front of every read-only query; where a statement starts in SQL read line by line |
| `odoo_open_migrate/runner/packing.py`, `testcopy.sql` | The finished database as two zips: a test copy (Odoo's own `neutralize`, then ours, then a look that nothing is on) and one to go live with |
| `odoo_open_migrate/compare.py`, `compare_records.py`, `compare_data.py` | Quality checks 1 to 8, ref against work, read-only; check 1's look at the records themselves when a count differs; the per-hop rename and merge tables |
| `odoo_open_migrate/compare_enterprise.py` | Checks 1 and 5 after Enterprise: models that are on one side only, and the rows that went with Enterprise or came with a record in an open app |
| `odoo_open_migrate/compare_expected.py` | Check 1 after Enterprise: a difference an open app is meant to make, `expected` only when it adds up record by record |
| `odoo_open_migrate/compare_values.py`, `compare_look.py`, `compare_types.py`, `compare_links.py` | Quality check 13: every stored value of every record by a hash per column, then the ids that differ; the links between records, values per company, number series ([docs/checks.md](docs/checks.md)) |
| `odoo_open_migrate/compare_known.py` | The differences a hop is meant to make, per hop, each measured and with its reason |
| `odoo_open_migrate/compare_opened.py` | Check 13 after Enterprise: a record compared with what the load scripts say it became (`became` in settled.json) |
| `odoo_open_migrate/compare_users.py` | Quality check 6: users, passwords, second step and effective rights; an added right fails |
| `odoo_open_migrate/compare_custom.py` | Quality checks 9 and 14 in plain words: what does not open or names what is gone, and where it is in Odoo |
| `odoo_open_migrate/screens/`, `runner/screens.py` | What looks at the result inside Odoo (`odoo shell`): every view, menu, page, filter, automation, template; a customer's view that does not fit is written the new way (`modern.py`), adjusted or switched off |
| `odoo_open_migrate/keep/oom_keep/` | Loaded beside Odoo in every update: a record a module stops shipping stays when a person changed or uses it (docs/spikes/shipped_records.md) |
| `odoo_open_migrate/data/renames.json`, `scripts/fetch_renames.py` | Columns and groups OpenUpgrade renames per hop, read from its scripts at the pinned commit |
| `tests/integration/test_docker_damage.py`, `damages.py`, `tests/fixtures/filled/` | A customer's records on forty apps, and every way to damage them a check must see |
| `tests/integration/test_docker_broken.py` | A customer's own view, automation, filter and template on a field 19.0 dropped: adjusted, or named |
| `odoo_open_migrate/compare_stock.py`, `compare_files.py`, `compare_sql.py` | Quality check 4: stock quantities, the value of the moves and the cost prices; check 5: attachments; the SQL they share |
| `odoo_open_migrate/sqltext.py` | SQL lexer: code, literals, comments; used by the read-only guard and the fix check |
| `odoo_open_migrate/editedviews.py` | Odoo's own views a person changed by hand that a Community backup's hops wrote back: named in the report, their old text in `left_behind.zip` (docs/spikes/edited_views.md) |
| `odoo_open_migrate/enterprisesteps.py` | The pipeline's part for an Enterprise backup: what is Enterprise, the two extra steps, `left_behind.zip` |
| `odoo_open_migrate/community/` | Those steps: `strip.sql` and `strip_records.py` take Enterprise off, `coverage.py` with `data/enterprise.json` says which open app takes over, `plan.py` and `code.py` what is installed from which pinned commit (`repos.json`), `kept.py` and `loads/` put the data in (`needs.json`: what each load uses of an open app, checked by `kept.needs`), `settle.py` exports the rest |
| `odoo_open_migrate/runner/community.py` | The same steps in Docker, and `same_version`: the one step of a Community backup on the target already (docs/spikes/same_version.md) |
| `scripts/try_enterprise.py`, `scripts/try_load.py` | Enterprise to Community start to end on stand-in modules (`--all`: every app with a load script); one load script on hand-written rows |
| `odoo_open_migrate/server/upload.py` | Streams a multipart upload, or a PUT's body, into the job folder with the cap enforced |
| `odoo_open_migrate/openupgrade_20/scripts/` | Our migration scripts for 19.0 to 20.0, in OpenUpgrade's layout and style, to be offered to OCA |
| `odoo_open_migrate/runner/ownscripts.py` | Lays those over a copy of OpenUpgrade's folder in the job; `own_scripts_overlap` when OpenUpgrade has the same one |
| `odoo_open_migrate/deviations/`, `docs/deviations.md` | Our own steps on a hop, one SQL file each after OpenUpgrade (`<name>.pre.sql` runs before it), with where each stands upstream; a recipe leaves one out with a `skip` fix |
| `docs/screens/` | Screenshots of every screen state at 1440 and 390 wide |
| `odoo_open_migrate/runner/` | Where hops run: Docker (`docker.py`) or pretend (`fake.py`) |
| `odoo_open_migrate/runner/dumpguard.py`, `isolation.py` | The backup is untrusted: dump.sql filtered into psql's restricted mode as a non-superuser owner; job containers' capabilities, runtime (`OOM_JOB_RUNTIME`) and log cap (docs/spikes/restore_isolation.md) |
| `odoo_open_migrate/runner/hostchecks.py` | What the host's Docker can do: the daemon, the runtime, the mounts, and a job network the host is not on (Docker 28) with the warning where it cannot |
| `docs/spikes/` | Measured answers to questions the design depends on, each with what ran |

## Checks

```bash
pip install -e ".[dev]"
ruff format --check . && ruff check .
pytest -q
python -m odoo_open_migrate check <backup.zip> [--json]
python -m odoo_open_migrate serve --fake   # the screens on http://127.0.0.1:8070, no Docker
```

CI (`.github/workflows/ci.yml`) runs the same on Python 3.12, and the Docker tests that need
PostgreSQL only. The ones with a real Odoo (`tests/integration/test_docker_*.py`, together over an
hour) run by hand before a release, on a machine with Docker 28 and 8 GB of memory, one file at a
time. `OOM_STUB_SERIES` (`16.0` to `19.0`) is the version the Enterprise ones start from:

```bash
OOM_DOCKER=1 pytest -q -m docker tests/integration --ignore-glob='*/test_docker_*.py'   # as CI
for t in tests/integration/test_docker_*.py; do OOM_DOCKER=1 pytest -q -m docker "$t"; done
```

## Rules

- English for code, commits and docs.
- No em-dashes in user-facing text (CLI output, API reasons, README).
- Max 500 lines per Python file. Split a module before it grows past that.
- ruff, the configuration in `pyproject.toml`.
- **No fallbacks.** A zip that cannot be read, a version we do not know, a
  module nobody analysed: each is a named reason, never a guess.
- **A design that depends on behaviour nobody measured is a spike first.**
  Write the spike in `docs/spikes/`, with exactly what ran and what came out.
- **A mistake in OpenUpgrade is fixed upstream.** Until it is in the pinned
  commit, a general repair is a step in `deviations/`, written down in
  docs/deviations.md; what one database needs goes in that job's recipe.
- Refusals are fixed words (`no_manifest`, `no_dump`, ...) the platform can
  branch on; the sentence beside them is for people.
- **CI runs once.** Agents build and test locally on their own branch;
  separate sessions share work by pushing branches, not by opening pull
  requests. One session merges them into one branch and opens one PR.
