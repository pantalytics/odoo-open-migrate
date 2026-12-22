# odoo-open-migrate: the contract

What the platform (`pantalytics/odoo-mcp-pro-admin`) may call, and what it
gets back. This file is the only thing the two repositories share; neither
imports the other. A change here is a change in both, in the same week.

Status per part: **built** means in this repository with tests;
**planned** means agreed shape, not built yet. The platform must not call a
planned route.

## Where it runs

v1 runs as one always-on server, the container in
[docs/deploy.md](docs/deploy.md), behind the platform's reverse proxy and
OIDC; it also holds the AI key. The worker per job below stays the later
target.

One worker server per job, made by the platform when an upgrade starts and
destroyed when it ends, whatever the outcome. The worker holds no platform
credential and no agent token; its only secrets are its OIDC client's (for
token introspection) and the key that signs its session cookies (Auth, below). It gets, per job, two signed one-use links:
one to fetch the backup zip from the customer's server, one to push the
result back as a new backup. Its disk goes with the server.

## The input: an Odoo backup zip

Odoo's own format, as the Database Manager's Backup (zip, includes
filestore) writes it: `dump.sql`, `filestore/`, `manifest.json` at the top
of the zip. The manifest's `version` / `major_version` say the series;
`modules` lists every installed module. Nothing else is read before the
upgrade starts.

A zip with `dump.sql` and no `manifest.json` is read too. Cloudpepper's
download is that shape (measured 2026-12-21 on a 19.0 Community download).
Then the dump is streamed up to the end of its
`COPY public.ir_module_module` block (plain SQL, columns found by name):
the installed modules with their `latest_version`, and the series from
`base`'s. Whether Odoo.sh's download carries a manifest is not measured;
either shape is read. See docs/spikes/backup_formats.md.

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
  "stops": [{"reason": "no_filestore", "detail": "The backup has no filestore, so attachments would not come along. Make the backup with the filestore included."}],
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
| `odoo_upgrade_service` | Enterprise 16 to 18. Odoo's service upgrades Odoo's modules; whether the subscription is valid only Odoo can say. Not in v1: always with the stop `enterprise_not_yet`, as the upload refuses it | no (v1) |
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
| `not_a_zip` | The file is not a zip, or its directory cannot be read | refused (exit 2) |
| `no_manifest` | No `manifest.json` at the top, and no `dump.sql` or no `ir_module_module` table in it | refused |
| `no_dump` | No `dump.sql` at the top (a `.dump` custom-format backup is not this format) | refused |
| `dump_custom_format` | No `manifest.json`, and `dump.sql` is in pg_dump's custom format (starts with `PGDMP`), not plain SQL | refused |
| `dump_unreadable` | No `manifest.json`, and the module table in `dump.sql` cannot be read: damaged, not UTF-8, cut off, a row that does not fit its header, a column missing, a line over 8 MiB, or no module table found within 30 minutes | refused |
| `manifest_unreadable` | `manifest.json` is not a JSON object, is over 1 MiB, or cannot be read from the zip (encrypted, damaged, a compression we cannot unpack) | refused |
| `no_modules` | The manifest (or dump.sql's module table) lists no installed modules | refused |
| `version_unknown` | The manifest names no version we can read, or dump.sql has no installed `base` with one | refused |
| `bad_module_name` | The manifest lists a module name that is not one of Odoo's (lower-case letters, digits and `_` only) | refused |
| `too_many_modules` | The manifest lists more than 5000 modules | refused |
| `zip_too_large_unpacked` | The zip says it unpacks to more than 100 GiB, or to more than 50 times its own size, or one entry over 1 MiB unpacks to more than 200 times its packed size (a zip bomb). Checked before anything is unpacked | refused |
| `no_filestore` | No `filestore/` folder: attachments and images would not come | stop (exit 1) |
| `enterprise_not_yet` | An Enterprise backup; v1 upgrades Community only | stop (exit 1) |

## The tool, the HTTP API and MCP (built)

```
python -m odoo_open_migrate serve [--jobs DIR] [--host 127.0.0.1] [--port 8070] [--fake] [--no-ai]
```

One process serves three doors onto the same pipeline (`pipeline.py`):
the tool's screens at `/`, the HTTP API under `/api`, and the MCP server at
`/mcp`. `--fake` runs the hops with `runner/fake.py` (no Docker; the hop
`--fake-fail` names fails until a fix is approved, and a fixed AI proposes
it), for trying the screens. `--no-ai` runs without the AI: a failed hop
shows its error and log, and no fix is proposed. Without `--no-ai` the AI
runs when `ANTHROPIC_API_KEY` is set; when it is off, `serve` says so and
why in one line. Without `--fake`, Docker must answer at startup, else
`serve` stops with `docker_missing` (exit 2), and the daemon must see the
jobs and cache folders at the paths `serve` sees them (the job containers
bind-mount them), else `mount_mismatch` (exit 2). As a container:
[docs/deploy.md](docs/deploy.md), with the rest of the settings
(`OOM_CACHE_DIR`, `OOM_IMAGE_PREFIX`, `OOM_AI_CAP_EUR`,
`OOM_TRUSTED_PROXIES`, `OOM_JOB_MEMORY`, `OOM_JOB_CPUS`, `OOM_SUPPORT_URL`,
and `OOM_UPLOAD_S3_*` for uploads through a bucket;
a value that does not fit is refused with its
reason, exit 2).

**Auth.** Identity is OpenID Connect, chosen once at startup, with no
fallback between the two modes:

- **OIDC**, when `OOM_OIDC_ISSUER` is set. The code is generic OIDC;
  Pantalytics points it at its Zitadel, so a person signs in with the same
  account as Odoo MCP Pro. The screens at `/` and every `/api` route want a
  session or a bearer token, `/mcp` wants a bearer token. Open:
  `GET /api/health`, `GET /version`, `/auth/*` and `GET /.well-known/oauth-protected-resource`
  (RFC 9728: this resource and its authorization server, for MCP clients).
- **Local**, without `OOM_OIDC_ISSUER`: no sign-in, every job is owned by
  `local`, and `serve` refuses to listen on anything but a loopback address
  (`no_token`, exit 2).

| Variable | What |
|---|---|
| `OOM_OIDC_ISSUER` | The issuer URL, for example `https://id.example.com`. Its `/.well-known/openid-configuration` is read at startup and must name the same issuer and an authorization, token, JWKS and introspection endpoint (`oidc_discovery_failed` otherwise, exit 2) |
| `OOM_OIDC_CLIENT_ID`, `OOM_OIDC_CLIENT_SECRET` | This app's client: the code swap and token introspection, both with HTTP Basic |
| `OOM_SESSION_SECRET` | At least 32 characters; signs the session and login cookies (`weak_session_secret`) |
| `OOM_BASE_URL` | Where people reach the tool, for example `https://migrate.example.com`; https unless it is loopback (`not_https`) |
| `OOM_OIDC_AUDIENCE` | A value the introspected token's `aud` must hold; for Zitadel, the project's id. Required with OIDC: without it a token the issuer made for any of its apps would do |
| `OOM_OIDC_ALLOWED_ORGS` | Optional: comma-separated organisation ids. Only people whose organisation is listed get in, `403 not_allowed` otherwise; unset, everyone the issuer signs in may in. Read from `urn:zitadel:iam:user:resourceowner:id` in the ID token (the login asks for scope `urn:zitadel:iam:user:resourceowner`), else userinfo (discovery must then name a `userinfo_endpoint`), and in every introspection answer |

`OOM_OIDC_ISSUER` without the other five is `oidc_incomplete` (exit 2),
never local mode.

*Browser.* Without a session, a page request is sent to
`/auth/login?next=<path>`, which redirects to the issuer (Authorization Code
with PKCE S256, scope `openid email profile`). The state, the nonce and the
verifier go in a signed cookie `oom_login` (ten minutes, path `/auth`); the
server keeps no state. `/auth/callback` swaps the code and checks the ID
token: RS256 against the issuer's JWKS (fetched again once for an unknown
key id), `iss`, `aud` (and `azp` when there are several), `exp`, `nonce`.
Then it sets `oom_session`: a signed cookie with `sub`, `email` and `name`,
HttpOnly, Secure (unless the base URL is loopback), SameSite=Lax, eight
hours, and goes back to `next` (a path on this site only). A refused sign-in
is a page with the reason: `login_expired`, `idp_refused`, `bad_state`,
`no_code`, `token_exchange_failed`, `bad_id_token`, and `not_allowed`
(403, the person's organisation is not in `OOM_OIDC_ALLOWED_ORGS`; a session
from before the list changed counts as signed out). `POST /auth/logout`
clears the session and goes to the issuer's `end_session_endpoint` (when it
has one) with `post_logout_redirect_uri=<base>/`. A cookie-signed request
that changes something and carries an `Origin` other than the base URL's is
`403 bad_origin`.

*API and MCP.* `Authorization: Bearer <access token>` from the same issuer,
checked by token introspection (RFC 7662) with the client's credentials:
`active` must be `true`, and `iss`, `exp` and `aud` (holding
`OOM_OIDC_AUDIENCE`) must fit; with `OOM_OIDC_ALLOWED_ORGS` the
organisation too (`403 not_allowed`). The answer is kept 60 seconds (never past the token's
`exp`). No or a dead token is `401 unauthorized` with
`WWW-Authenticate: Bearer resource_metadata="<base>/.well-known/oauth-protected-resource"`;
an issuer that does not answer is `503 idp_unreachable`.

*Whose job.* A job belongs to the `sub` that uploaded it (`owner` on the
job). Every job route and every `migrate_*` tool sees only the caller's own
jobs; another person's job is `404 no_job`, the same answer as for a job
that is not there. `GET /api/me` says who is signed in. A person has at
most 3 jobs that are not `done` or `failed` (uploads still coming in
count); a fourth upload is `409 too_many_jobs` until one finishes or is
removed (`DELETE /api/jobs/{id}`).

*Register at the issuer (the platform's step).* One OIDC web application,
confidential (client secret, Basic), Authorization Code with PKCE, its
client id and secret in the two variables above; redirect URI
`<base>/auth/callback`, post-logout redirect URI `<base>/`. In Zitadel it
goes in the same project as Odoo MCP Pro's apps, so that the access tokens
MCP Pro's clients get are ones this client may introspect.

**Errors** are JSON `{"reason": "<fixed word>", "detail": "<sentence>"}` with
a 4xx or 5xx status: 401 `unauthorized`, 401 or 403 `upload_refused`, 404
`no_job` / `no_such_app` / `no_such_fix` / `no_log` / `no_bucket` /
`no_upload`, 409 `wrong_state` (the job is not in a state that
takes the call; a query while the job is `running` too) / `no_ai_key` /
`target_changed` (start named another target than the job has: the page
is stale) / `fix_not_pending` (the fix was already approved) / `other_hop`
(the fix is for another hop than the one the job stopped at) / `ai_busy`
(approve, retry or a chat while the AI is still looking, `report.agent.busy`,
or answering another chat, `report.agent.chatting`) /
`not_retryable` (retry on a failure a retry cannot cure) / `too_many_jobs`
/ `busy` (`migrate_upload` by link while two downloads run), 403
`not_allowed`, 422 for a body
that does not fit (`bad_request`, also a multipart body that is broken, has
a part header past 8 headers or 4096 bytes, or broke off before its
closing delimiter: no job is left; `bad_json`, `no_file`, `empty_file` (a
0-byte upload), `one_source`, `target_unsupported`,
`edition_change_not_yet`, `not_read_only`, `query_failed`, `bad_db`, the
refusals above, and a code source's own refusal), 413 `too_big` (a backup
over 20 GiB through any door, refused as soon as the `Content-Length` or
the bytes so far say so; an app's zip over 200 MB; `data_base64` over 64
MiB), 503 `pypi_unreachable` (picking the target asks PyPI which apps are
OCA's, and PyPI did not answer; try again), 507 `no_disk` (the worker's
free disk is less than the zip's size times 3 plus the number of hops,
checked before the upload is written and before the run starts), 502
`bucket_unreachable` (the upload bucket did not answer). A
refused upload leaves no job behind, and its sentence names the file as
it was sent (or "the file"), never the worker's copy. PyPI's answers are
kept 10 minutes.

### Job states

`uploaded` → `needs_code` (apps not from Odoo or OCA wait for code) →
`ready` → `running` → `needs_fix` (a hop failed; the AI may propose a fix)
→ `running` again after a yes → `done`. Or `failed` (refused, or a step no
fix can help; `error.reason` says which) or `gave_up` (5 fixes on one hop
did not help; a person takes over). A job left `running` when the worker
process restarted is `failed` with `worker_restarted` once it is back (the
run's thread died with it; start again with a new upload), and a stale
`report.agent.busy` is cleared with the same reason. At startup the worker
removes the containers and databases of every job that is not `running` or
`needs_fix`; a run that ends `failed` or `gave_up` removes its own (only
`needs_fix` keeps them, for the rerun). A job runs at most 8 hours of wall
clock in all, the time waiting in `needs_fix` not counted
(`report.run_seconds`); past it the run ends `failed` with `too_long`.

A failure a retry can cure (`oca_fetch_failed`, `openupgrade_fetch_failed`,
`image_pull_failed`, `docker_failed`, `worker_restarted`, `snapshot_failed`,
`restore_failed`, `check_timed_out`) has `retryable: true` on the job, and
`POST /api/jobs/{id}/retry` takes it: back to `ready` (start again), or,
when a hop had passed and the worker did not restart since, `running`
again from where it broke (`report.snapshots_kept` says how: `snapshot`
takes the snapshot that broke again, `rollback` goes back to the snapshot
of the hop that broke, `finish` only checks and packs again when every hop
had passed). A broken rollback keeps nothing: its retry starts afresh. A run that cannot get an
app's code ends `failed` before the restore: `oca_fetch_failed` (the OCA
release on PyPI could not be fetched or checked; the code is fetched when
the run starts, not when the target is picked) or `code_missing` (an app
marked found has no code folder on the worker).

Backups v1 does not upgrade end `failed` at upload, with the sentence in
`error.detail`: `enterprise_not_yet`, `saas_series`, `too_old`, `too_new`,
`no_filestore`.

**The check after upload.** Before anything can act on a backup, its
`dump.sql` is read through the restore's own filter (`runner/dumpguard.py`)
as a dry run: streamed to its end, no psql and no container (`precheck.py`).
It runs in the background (`checksteps.py`), at most 2 at a time on a
worker: the upload (multipart, bucket, `migrate_upload`) answers as soon as
the zip is stored and read, with `report.check` `{"ok": null, "busy": true,
"started_at"}` and `"checking": true` on the job, and the screen says
"Checking your backup". It ends `{"ok": true, "checked_at"}`, or the job
`failed` with the filter's own word and `report.check` `{"ok": false,
"reason", "checked_at"}`, its zip removed: `dump_meta_command` (a psql
command such as `\!`), `dump_bad_copy` (a COPY that is not pg_dump's `COPY
... FROM stdin;`, for example `TO PROGRAM`), `extension_not_allowed`,
`dump_custom_format`, `dump_unreadable` (a line over 8 MiB outside table
data, a damaged entry, or an error the filter did not name). The bound is
the restore's own, 8 hours: past it the job is `failed` with
`check_timed_out`, which keeps the zip and is retryable (`retry` checks
again). A job removed while it is checked stops its check. A check a
restart cut off begins again at startup.

Start refuses while the check runs (`409 checking`), and refuses a job
whose check failed (`409 check_not_passed`). A job made before the check
existed has no `report.check`: its start begins the check and answers
`checking`; start again once `checking` is false. The isolation of the
restore (the filter again, psql's restricted mode, a non-superuser owner,
gVisor) stays the boundary; this gate is in front of it.

**Consent before the first start.** A job does not start until the person
confirmed, once per job, the sentence in the job's `consent.text` (a draft
for legal review: "I have the right to upload this backup, and I am
responsible for what is in it."). The screen shows it as a checkbox above
Start; Start stays disabled until it is ticked, and its request carries
`{"consent": true}`. It is recorded as `report.consent`: `{"text", "sub",
"door", "at"}`, and no later start or retry of the job asks again.

Who may record it: with OIDC only the signed-in screen (`door` `screen`):
a session cookie, no bearer token, a JSON body (`Content-Type:
application/json`) and an `Origin` header equal to `OOM_BASE_URL`'s origin;
a missing Origin is refused for this. A bearer token (the API, MCP) never
can. In local mode (no OIDC, loopback only, for self-hosters) nothing tells
a person from a script on the same machine, so it is recorded with `door`
`local`. Refusals, both `consent_needed`: `409` without `{"consent": true}`
("Tick the box above Start on this job's screen first."), `403` when the
request may not record it.

### Routes

| Route | Body | Answer |
|---|---|---|
| `GET /api/health` | | `{"ok": true, "version": "0.1.0", "docker": true, "ai": true, "bucket": false, "support_url": null}`, no auth. `docker`: the runner is Docker and it answers (false with `--fake`); `ai`: an AI key is set; `bucket`: uploads go through the bucket (`OOM_UPLOAD_S3_*` set, see "Uploads through a bucket"), and the screen shows the bucket's drop zone instead of the multipart form; `support_url`: `OOM_SUPPORT_URL`, where the screens send a person for help (null: no link) |
| `GET /version` | | `{"version": "0.1.0", "commit": "<40 hex>"}`, no auth: the commit the image was built from (build arg `GIT_SHA`), `null` without it |
| `GET /api/me` | | `{"mode": "oidc" or "local", "sub", "email", "name"}` |
| `GET /api/jobs` | | `{"jobs": [...]}`: the caller's own jobs, newest first |
| `POST /api/jobs` | multipart, field `file`: the backup zip | `201` the job. Written to the job's folder while it arrives |
| `POST /api/uploads` | | `{"token", "endpoint": "/api/uploads/<token>/s3", "max_bytes"}`: a token for one backup into the bucket, for the caller only, 20 GiB, 24 hours. `409 too_many_jobs` when the caller has 3 open jobs; `404 no_bucket` without a bucket |
| `POST /api/uploads/check` | `{"size": <bytes>}`: the file just chosen | `{"ok": true}`, or the refusal `from-upload` would give for that size now: `413 too_big`, `507 no_disk`, `409 too_many_jobs`. Nothing is made; the screen asks it before the upload starts. `404 no_bucket` without a bucket |
| `POST /api/uploads/{token}/s3/{put,create,part,list,complete,abort}` | the library's | the library's signing routes: a presigned URL per S3 request, which the browser sends to the bucket itself |
| `POST /api/jobs/from-upload` | `{"token", "key", "name"}`: the token, the object's key and the file's name, from the drop zone's `file-upload:done` | `201` the job. The object is copied from the bucket into the job's folder |
| `GET /api/jobs/{id}` | | the job (below) |
| `DELETE /api/jobs/{id}` | | `{"job": "<id>", "deleted": true}`: the job's containers and volumes and its folder (backup, copies, logs, result) are gone. Not while `running` or while the AI looks or chats (`409 wrong_state`) |
| `POST /api/jobs/{id}/target` | `{"target": "19.0", "edition": null}` | the job, `needs_code` or `ready`. Only versions in `targets`; an `edition` other than the backup's is `edition_change_not_yet`. The same target again changes nothing; another target sorts the apps again and removes the code given for them (it was for the other version): `report.code_reset` is then `{"target": "<the old target>", "modules": [...]}`, the apps whose code went. An app left out stays left out |
| `POST /api/jobs/{id}/apps/{module}` | multipart `file` (a zip of the module, at most 200 MB), or `{"github": "https://github.com/o/r@19.0"}` (`http://` or no scheme is read as `https://`; another host is `not_github`), or `{"leave_out": true}` | the job |
| `POST /api/jobs/{id}/start` | `{"target": "19.0", "consent": true}`, both optional: the target the screen showed, and the person's tick (see "Consent before the first start") | the job, `running`; another target than the job's is `target_changed`; `checking`, `check_not_passed`, `consent_needed` as above |
| `POST /api/jobs/{id}/retry` | | the job, `ready` or `running` (see Job states) |
| `POST /api/jobs/{id}/fixes/{fix}/approve` | | the job, `running`: the fix joins the recipe and the hop runs again from its snapshot |
| `POST /api/jobs/{id}/fixes/{fix}/reject` | | the job, still `needs_fix`; the proposal is gone |
| `POST /api/jobs/{id}/chat` | `{"text": "..."}` | `{"answer": "...", "job": {...}}`. When the person asks for a change and the AI proposes one, it is the job's `proposal`, waiting for approve or reject. Only on a job in `needs_fix`, `failed` or `gave_up` (`wrong_state`); one chat at a time (`ai_busy`) |
| `GET /api/jobs/{id}/report` | | `{"job", "state", "error", "report"}` |
| `GET /api/jobs/{id}/log?hop=16.0 to 17.0&lines=200` | | `text/plain`: the last lines (at most 2000) of a hop's log (default: the hop the job is at), quoted values taken out line by line; `no_log` when there is none |
| `GET /api/jobs/{id}/result` | | the upgraded zip (`<name>-odoo19.zip`), once `done` |

The job, as `GET /api/jobs/{id}` answers it:

```json
{
  "id": "3f9a0c1b2d4e", "filename": "acme.zip", "source": "16.0",
  "edition": "community", "modules": 84, "state": "needs_fix",
  "target": "19.0", "mode": "test",
  "hops": ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"],
  "hop": "17.0 to 18.0", "done_hops": ["16.0 to 17.0"], "step": [2, 3],
  "apps": [{"module": "x_custom_quote", "kind": "other", "state": "found",
            "source": "https://github.com/o/r@19.0", "version": "19.0", "detail": ""}],
  "error": {"reason": "hop_failed", "detail": "<the error in a few words>",
            "hop": "17.0 to 18.0", "log_tail": "<last lines of the hop's log>"},
  "tries": {"17.0 to 18.0": 0},
  "report": {"not_analysed": [], "hops": [{"hop": "16.0 to 17.0", "ok": true, "seconds": 812.4, "log": "<path>"}],
             "agent": {"busy": false, "calls": [{"tool": "query", "sql": "SELECT ...", "is_error": false}]},
             "approvals": [{"fix": "a1b2c3d4", "door": "screen", "sub": "<sub>", "at": "<iso time>"}],
             "check": {"ok": true, "checked_at": "<iso time>"},
             "consent": {"text": "<the sentence ticked>", "sub": "<sub>", "door": "screen" or "local", "at": "<iso time>"},
             "run_seconds": 1624.8, "checks": [{"n": 7, "name": "...", "ok": true, "detail": ""}]},
  "chat": [{"role": "person", "text": "..."}, {"role": "ai", "text": "..."}],
  "proposal": {"id": "a1b2c3d4", "hop": "17.0 to 18.0", "when": "pre", "kind": "sql",
               "body": "...", "why": "...", "by": "agent", "approved": false},
  "fixes": [], "ai": true, "targets": ["19.0", "18.0", "17.0"], "retryable": false,
  "checking": false,
  "consent": {"given": true, "text": "I have the right to upload this backup, and I am responsible for what is in it."},
  "ai_cost_eur": 0.0, "created_at": "...", "updated_at": "..."
}
```

`proposal` is the newest fix not yet approved for the hop the job stopped
at. `report.agent.busy` is true while the AI is still looking; on a failed
look it has `reason` and `detail` (`ai_cap`, `ai_steps`, `ai_refused`,
`ai_cut_off`, `ai_key_refused`, `ai_model_unknown`, `ai_bad_request`,
`ai_rate_limited` (the AI API is rate limiting us), `ai_unreachable`).
While a chat is answered `report.agent.chatting` is true and
`report.agent.reserved_eur` holds what is left under the job's AI cap, so
nothing else can spend it; both go once the AI answered, and `ai_cost_eur`
keeps what it really cost.
`report.agent.calls` logs every tool call the AI made (`tool`, the `sql`
or `hop`, `is_error`; never the rows).
`report.approvals` says who said yes to which fix: `door` is `screen` (a
session, or local use), `api` (a bearer token) or `mcp`, `sub` the person.
`retryable` is true on a `failed` job that `retry` takes. `checks` is the
quality test (docs/plan.md section 5); `ok: null` means not run
(`detail` "not run in v1") or not finished (`detail` `check_timeout`).

### Uploads through a bucket

Optional, on when the `OOM_UPLOAD_S3_*` settings are set (the names and
which are secret: [README.md](README.md); read with the library's
`Bucket.from_env("OOM_UPLOAD_S3")`). The browser then sends the backup
straight to the bucket in parts, through the drop zone of
[odoo-open-file-upload](https://github.com/pantalytics/odoo-open-file-upload),
and the server only signs. With none set, `serve` logs that uploads come in
as multipart and `POST /api/jobs` is the only upload; with some set it stops
with `misconfigured` (exit 2), naming what is missing.

1. `POST /api/uploads` gives the caller a token: their `sub`, their key
   prefix `jobs/<the first 16 hex of sha256(sub)>/`, 20 GiB, 24 hours. All of
   a person's tokens share that prefix, so the 20 GiB is what they may hold
   in the bucket at once, however many tokens they ask for (`over_budget`
   past it). The upload token's key is derived from `OOM_SESSION_SECRET`
   (random per process in local mode). A caller with 3 open jobs gets no
   token (`409 too_many_jobs`).
   When a file is chosen the screen asks `POST /api/uploads/check` with its
   size, so `too_big`, `no_disk` and `too_many_jobs` come before a byte is
   sent.
2. The drop zone asks the six signing routes under `endpoint` for each S3
   request. Their bodies, answers and errors (`{"error": <reason>}`) are in
   the library's [README](https://github.com/pantalytics/odoo-open-file-upload#the-signing-routes).
3. On `file-upload:done` the screen calls `POST /api/jobs/from-upload`. The
   server checks the token and the object (`signer.check`), runs the same
   checks as the multipart upload (size, disk, open jobs), streams the
   object into the job's `backup.zip` and reads it as any upload. A
   connection that breaks or a stream that ends early is resumed from the
   bytes written, at most 3 times. The screen offers no Cancel during this
   step: the bytes are in, and the server makes the job either way.
   The access log shows the signing routes as `/api/uploads/<token>/s3/...`,
   never the token.

Refusals of `from-upload`: `401` or `403 upload_refused` (the token is
expired or forged, or the key is not under its prefix),
`413 too_big`, `404 no_upload` (no such object, or a token of another person),
`502 bucket_unreachable`, and the multipart upload's own: `409
too_many_jobs`, `507 no_disk` and a backup's refusals. Once the token
checks out and the key is the caller's, the object is deleted from the
bucket whatever happens next, a refused zip included. A bad token, another
person's token or a key outside the prefix deletes nothing. The bucket's
lifecycle rule removes anything left behind after 2 days.

*Platform change that follows.* This adds routes and one field to
`/api/health`; the MCP tools and their contract do not change. The platform
(`odoo-mcp-pro-admin`) passes the bucket settings to the container, and
forwards the `migrate_*` tools on its own `/mcp` to this server's `/mcp`,
with the member's own token.

### MCP tools (streamable HTTP at `/mcp`)

The same calls as the routes, for a member's own AI (plan 3.5: one set of
tools, two doors). A refusal is a tool error `<reason>: <sentence>`.

| Tool | Arguments | Does |
|---|---|---|
| `migrate_upload` | `url` (a public https link the worker can GET) or `data_base64` (at most 64 MiB of text, else `too_big`: send a url); `filename` | `POST /api/jobs`. The link's host must resolve to public addresses only (no private, loopback, link-local or reserved address), checked again on each redirect (at most 3), else `bad_url`; any other failure to download is `fetch_failed`; over 20 GiB is `too_big`. At most 2 downloads by link at a time on a worker, a third is `busy` (try again in a few minutes); `too_many_jobs` as for the route |
| `migrate_status` | `job` | `GET /api/jobs/{id}` |
| `migrate_set_target` | `job`, `target` (default `19.0`), `edition` | `.../target` |
| `migrate_add_code` | `job`, `module`, `github` or `leave_out` | `.../apps/{module}` |
| `migrate_start` | `job`, `target` (optional, the version expected) | `.../start`. While the backup is checked it is `checking` (poll `migrate_status` until `checking` is false). It cannot give the person's consent: without one recorded it is `consent_needed` with a sentence that names the job's screen link (`OOM_BASE_URL` + `/#job=<id>`), where the person ticks the box and presses Start; the AI hands them the link. Once recorded (and on every later start) it starts as before |
| `migrate_retry` | `job` | `.../retry` |
| `migrate_read_log` | `job`, `hop` (default: where the job is), `lines` | the last lines of the hop's log, redacted line by line (quoted values out, names kept) |
| `migrate_query` | `job`, `sql`, `db` (`work` or `ref`) | one read-only `SELECT` or `WITH` statement, the same rule as the AI's (`runner/readonly.py`); at most 20 rows, each value cut at 200 characters; not while `running` |
| `migrate_propose_fix` | `job`, `when` (`pre`/`post`), `kind` (`sql`/`uninstall`/`rename`), `body`, `why` | a fix for the hop the job stopped at, not yet approved |
| `migrate_approve_fix` | `job`, `fix_id` | `.../fixes/{fix}/approve`, only after the person said yes; recorded with `door: mcp` |
| `migrate_report` | `job` | `.../report`, the same `{job, state, error, report}` |
| `migrate_delete` | `job` | `DELETE /api/jobs/{id}`, the same answer and refusals |

## Worker HTTP API for the platform (planned)

The platform's own door: a job from two signed links instead of an
upload. Not built yet; the routes above are the person's and the agent's
door on the same worker.

The worker listens on HTTPS only, with a key and a self-signed certificate
the platform makes for it and pins, the same way as the hosting agent. Every
route but `/health` wants a bearer token from the same issuer as above (the
platform's own service user), checked by introspection like any other; there
is no shared worker token. Whose job a platform order makes (the member it is
for) is settled when this door is built. One job per worker.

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
| `restore_failed` | The dump did not load into the worker's PostgreSQL. It loads as the database's owner, not a superuser, so a dump that asks for more (`COPY ... PROGRAM` in a function, `lo_export`, `ALTER SYSTEM`, an extension that is not trusted) stops here |
| `dump_meta_command` | `dump.sql` holds a psql command (`\!`, `\o`, `\i`, `\copy`, ...), which Odoo's and pg_dump's backups never do. Only pg_dump's own `\restrict <key>` first and `\unrestrict <key>` last are taken. Nothing of the command ran |
| `extension_not_allowed` | `dump.sql` asks for a PostgreSQL extension we do not install. Taken: the ones trusted in the image (pg_trgm, unaccent, pgcrypto, uuid-ossp, ...), which the database's owner makes itself; `pg_stat_statements` and `pg_buffercache`, made beforehand by the worker; `plpgsql`, always there. Refused among others: `postgres_fdw`, `dblink` (network), `adminpack` (files), and any extension the image does not ship |
| `job_from_older_version` | The job's database was made by an older version of the worker. Start the upgrade again |
| `dump_bad_copy` | `dump.sql` holds a COPY that is not pg_dump's `COPY <table> (<columns>) FROM stdin;` on its own line (`TO PROGRAM`, `FROM PROGRAM`, a server file). Nothing of it ran |
| `hop_failed` | An OpenUpgrade hop exited non-zero; `hop` says which |
| `no_subscription_code` | Enterprise database without `database.enterprise_code` in `ir_config_parameter`; Odoo's service would refuse it |
| `odoo_refused` | Odoo's upgrade service did not accept the request (subscription, contract, or its own error, quoted) |
| `odoo_failed` | Odoo's upgrade service accepted the request and reported a failed upgrade |
| `push_failed` | The result link refused the upgraded zip |

### Crons and mail servers

From the restore on, every `ir_cron`, `ir_mail_server` and `fetchmail_server`
row is off, before any Odoo process starts on the database, and Odoo runs with
`--workers=0 --max-cron-threads=0`. A test run's result keeps them off (and
`database.is_neutralized` set, so Odoo shows its banner); a production run's
result gets back on exactly the rows that were on in the backup. The job's
`report.schedules` says which: `{"off_during_run": true, "in_result": "off" |
"as_in_backup", "switched_back_on": {"ir_cron": <n>, ...} | null}`.

### What the worker never does

- Store or log the subscription code. It is read from the database itself
  when Odoo's script asks for it, and never sent to the platform.
- Send anything anywhere but the two links and, for Enterprise, Odoo's
  upgrade platform (`upgrade.odoo.com`), which Odoo's own script talks to.
- Keep anything once the server is destroyed.

## Contract changes

- 2026-12-22, the check after upload and consent: new reasons
  `checking`, `check_not_passed`, `check_timed_out` (retryable) and
  `consent_needed`, the start body's `consent`, `report.check`,
  `report.consent` and the job's `checking` and `consent`. The MCP tools
  are the same; `migrate_start` gains the refusal `consent_needed`. No
  platform change follows: MCP Pro forwards `migrate_*` as they are, and the
  AI passes the tool's sentence (with the link) on to the person.
