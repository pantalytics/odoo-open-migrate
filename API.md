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
| `same_version` | Community, already on the target major. No version to upgrade: the job loads, checks and packs it ("Same version" below). Not a refusal | yes |
| `openupgrade` | Community 16 to 18; OpenUpgrade covers every installed module on every hop (`Done` or `Nothing to do`) | yes |
| `not_yet` | Community 16 to 18; at least one module is not covered. `not_covered` names each with its first gap | no |
| `enterprise_to_community` | Enterprise 16 to 19. Enterprise's modules go, open apps take over what they can; every other module is judged as above. `enterprise_apps` lists the apps with a `verdict` | yes |
| `too_new` | Newer than the target, or a SaaS series above it (`saas~19.2`). Odoo has no downgrade | no |
| `too_old` | Below 16.0 | no |
| `saas_series` | An Odoo Online series between two majors (`saas~17.2`) | no |

Per module and hop the status is OpenUpgrade's word (`Done`,
`Nothing to do`) or one of ours: `not analysed` (Odoo's own, and OpenUpgrade
has an empty row for it or none), `dropped` (Odoo's own until this hop; the
next version has no code for it under any name), or `unknown` (not Odoo's:
the customer's own, a third party's). What is Odoo's own is read from Odoo
Community's repository, per version (`data/odoo-<series>.json`). A module
OpenUpgrade merged or renamed ("Merged into account.") is followed under its
new name on the next hop.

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
`OOM_SOURCE_URL`, and `OOM_UPLOAD_S3_*` for uploads through a bucket;
a value that does not fit is refused with its
reason, exit 2).

**Auth.** Identity is OpenID Connect or, for a self-hoster, one shared
password, chosen once at startup, with no fallback between the modes:

- **OIDC**, when `OOM_OIDC_ISSUER` is set. The code is generic OIDC;
  Pantalytics points it at its Zitadel, so a person signs in with the same
  account as Odoo MCP Pro. The screens at `/` and every `/api` route want a
  session or a bearer token, `/mcp` wants a bearer token. Open:
  `GET /api/health`, `GET /version`, `/auth/*` and `GET /.well-known/oauth-protected-resource`
  (RFC 9728: this resource and its authorization server, for MCP clients),
  and `/api/links/*`, where the signed link itself is the permission
  ("Signed links").
- **Password**, when `OOM_PASSWORD` or `OOM_PASSWORD_FILE` is set: the same
  routes are closed and open as with OIDC, the session comes from the one
  password and the bearer token is `OOM_API_TOKEN` ("With one password",
  below). The files of the sign-in page are open too (`/app.css`, `/ui.js`,
  `/signin.js`, `/logo.png`, the font); there is no protected-resource
  metadata (404). Beside any `OOM_OIDC_*` it is `two_sign_ins` (exit 2).
- **Local**, without either: no sign-in, every job is owned by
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

*With one password.* Everyone who signs in is the same person, `local`, so a
jobs folder used in local mode keeps its jobs; everyone sees all jobs.

| Variable | What |
|---|---|
| `OOM_PASSWORD` | 12 to 1024 characters (`bad_password`) |
| `OOM_PASSWORD_FILE` | Or a file that holds it; a line end at the end does not count. `bad_password_file` when it cannot be read, `two_passwords` when both are set |
| `OOM_BASE_URL` | As with OIDC, needed (`password_incomplete`, `not_https`) |
| `OOM_SESSION_SECRET` | Optional, at least 32 characters. Unset: random per process, so a restart ends the sessions and the signed links |
| `OOM_API_TOKEN` | Optional: the static bearer token for `/api` and `/mcp`, 32 to 1024 ASCII characters without spaces, not the password (`bad_api_token`). Unset: no bearer token gets in. Without a password it is `password_incomplete` |

`GET /auth/login?next=<path>` is the sign-in page. `POST /auth/login` with
`{"password", "next"}` answers `{"next"}` (a path on this site only) and sets
`oom_session` as below, with a key that holds the password too, so a new
password ends every session. Refused: `401 wrong_password`, `403 bad_origin`
(an `Origin` other than the base URL's), `422 bad_request`, and
`429 too_many_tries` with `Retry-After` after 5 wrong ones from one address
(an IPv6 /64 counts as one) or 100 from everyone in 15 minutes, for the right
password too. The address is the proxy's unless `OOM_TRUSTED_PROXIES` names it.
`POST /auth/logout` clears the session and goes to the sign-in page. Signing
out clears that browser's cookie only; a restart (without
`OOM_SESSION_SECRET`) or a new password ends all of them. A `401` on the API
or MCP carries `WWW-Authenticate: Bearer`.

`OOM_OIDC_ISSUER` without the other five is `oidc_incomplete` (exit 2),
never local mode.

*Browser, with OIDC.* Without a session, a page request is sent to
`/auth/login?next=<path>`, which redirects to the issuer (Authorization Code
with PKCE S256, scope `openid email profile`). The state, the nonce and the
verifier go in a signed cookie `oom_login` (ten minutes, path `/auth`); the
server keeps no state. `/auth/callback` swaps the code and checks the ID
token: RS256 against the issuer's JWKS (fetched again once for an unknown
key id), `iss`, `aud` (and `azp` when there are several), `exp`, `nonce`.
Then it sets `oom_session`: a signed cookie with `sub`, `email` and `name`,
HttpOnly, Secure (when the base URL is https), SameSite=Lax, eight
hours, and goes back to `next` (a path on this site only). A refused sign-in
is a page with the reason: `login_expired`, `idp_refused`, `bad_state`,
`no_code`, `token_exchange_failed`, `bad_id_token`, and `not_allowed`
(403, the person's organisation is not in `OOM_OIDC_ALLOWED_ORGS`; a session
from before the list changed counts as signed out). `POST /auth/logout`
clears the session and goes to the issuer's `end_session_endpoint` (when it
has one) with `post_logout_redirect_uri=<base>/`. A cookie-signed request
that changes something and carries an `Origin` other than the base URL's is
`403 bad_origin`.

*API and MCP, with OIDC.* `Authorization: Bearer <access token>` from the same issuer,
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
that is not there. `GET /api/me` says who is signed in, and how (`mode`: `oidc`, `password`, `local`). A person has at
most 3 jobs that are not `done`, `needs_review` or `failed` (uploads still coming in
count); a fourth upload is `409 too_many_jobs` until one finishes or is
removed (`DELETE /api/jobs/{id}`).

*Register at the issuer (the platform's step).* One OIDC web application,
confidential (client secret, Basic), Authorization Code with PKCE, its
client id and secret in the two variables above; redirect URI
`<base>/auth/callback`, post-logout redirect URI `<base>/`. In Zitadel it
goes in the same project as Odoo MCP Pro's apps, so that the access tokens
MCP Pro's clients get are ones this client may introspect.

**Errors** are JSON `{"reason": "<fixed word>", "detail": "<sentence>"}` with
a 4xx or 5xx status: 401 `unauthorized`, 401 or 403 `upload_refused`, 403
`bad_link` (a signed link that is changed, expired or of the other kind),
405 `method_not_allowed` (on `/api/links/*`), 404
`no_job` / `no_such_app` / `no_such_fix` / `no_log` / `no_bucket` /
`no_upload` / `no_result` (the result zip is gone), 409 `wrong_state` (the job is not in a state that
takes the call; a query while the job is `running` too) / `no_ai_key` /
`target_changed` (start named another target than the job has: the page
is stale) / `fix_not_pending` (the fix was already approved) / `other_hop`
(the fix is for another hop than the one the job stopped at) / `ai_busy`
(approve, retry or a chat while the AI is still looking, `report.agent.busy`,
or answering another chat, `report.agent.chatting`) /
`not_retryable` (retry on a failure a retry cannot cure) / `too_many_jobs`
/ `busy` (`migrate_upload` by link while two downloads run) / `link_used`
(an upload link takes one upload), 403
`not_allowed`, 422 for a body
that does not fit (`bad_request`, also a multipart body that is broken, has
a part header past 8 headers or 4096 bytes, or broke off before its
closing delimiter: no job is left; `bad_json`, `no_file`, `empty_file` (a
0-byte upload), `one_source`, `target_unsupported`,
`edition_change_not_yet`, `no_target`, `empty_message` (a chat without text),
`bad_base64`, `not_read_only`, `query_failed`, `query_too_big` (an
answer over 1 MiB before it is cut), `query_timeout`, `bad_db`, `no_such_db`, the
refusals above, a code source's and a fix's, both below), 413 `too_big` (a backup
over 10 GiB through any door, refused as soon as the `Content-Length` or
the bytes so far say so; an app's zip over 200 MB; `data_base64` over 64
MiB), 503 `pypi_unreachable` (picking the target asks PyPI which apps are
OCA's, and PyPI did not answer; try again), 507 `no_disk` (the worker's
free disk is less than the zip's size times 3 plus the number of hops,
checked before the upload is written and before the run starts, or the disk
filled up while the bytes came in or a zip was unpacked), 502
`bucket_unreachable` (the upload bucket did not answer). A
refused upload leaves no job behind, and its sentence names the file as
it was sent (or "the file"), never the worker's copy. PyPI's answers are
kept 10 minutes.

The code of an app is refused (422) with `not_a_zip`, `unsafe_code` (a path
outside the zip, or a symlink), `not_github`, `clone_failed`, `no_git`,
`not_a_module` (no `__manifest__.py`), `module_missing` (a module, but not this
one), `manifest_unreadable` or `wrong_version`; `too_big` is 413.

A proposed fix is refused (422) with `bad_when`, `bad_kind`, `empty_body`,
`body_too_long`, `bad_module`, `bad_rename`, `bad_skip` (no step of ours on
this hop has that name), `bad_sql`, `hidden_text` (a character no screen shows)
or `no_why`.

A run can also end `failed` with `pack_failed` (the result zip could not be
written) or `own_scripts_overlap` (OpenUpgrade now has a script we ship too).

### Job states

`uploaded` → `needs_code` (apps not from Odoo or OCA wait for code) →
`ready` → `running` → `needs_fix` (a hop failed; the AI may propose a fix)
→ `running` again after a yes → `done`, or `needs_review`: every hop passed
and both results are there, but a quality check failed or did not finish.
`problems` on the job and in the report names those checks: `[{"n", "name",
"detail", "failed"}]`, `failed` false for one that did not finish (`[]` on a
job in `done`). A program treats `needs_review` as finished and shows
`problems` before it offers the result. Or `failed` (refused, or a step no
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
`image_pull_failed`, `docker_failed`, `container_killed` (Odoo's container was
stopped from outside or out of memory), `no_disk` (full while the result was
written), `worker_restarted`, `snapshot_failed`,
`restore_failed`, `check_timed_out`) has `retryable: true` on the job, and
`POST /api/jobs/{id}/retry` takes it: back to `ready` (start again), or,
when a hop had passed and the worker did not restart since, `running`
again from where it broke (`report.snapshots_kept` says how: `snapshot`
takes the snapshot that broke again, `rollback` goes back to the snapshot
of the hop that broke, `finish` only checks and packs again when every hop
had passed). A broken rollback keeps nothing: its retry starts afresh.

A job on `needs_fix` has `retryable: true` too: what stopped the step can have
been passing, or a fault of this tool that is mended by now. `retry` then
answers `running` and runs that step again from its snapshot with the fixes
already approved. It counts no try, and a proposal keeps waiting for its yes;
while the AI looks it is `409 ai_busy`. A run that cannot get an
app's code ends `failed` before the restore: `oca_fetch_failed` (the OCA
release on PyPI could not be fetched or checked; the code is fetched when
the run starts, not when the target is picked) or `code_missing` (an app
marked found has no code folder on the worker).

Backups v1 does not upgrade end `failed` at upload, with the sentence in
`error.detail`: `saas_series`, `too_old`, `too_new`,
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
data, one that stops halfway, a damaged entry, or an error the filter did not name). The bound is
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

### Routes

| Route | Body | Answer |
|---|---|---|
| `GET /api/health` | | `{"ok": true, "version": "0.1.0", "docker": true, "ai": true, "bucket": false, "support_url": null, "source_url": "https://..."}`, no auth. `docker`: the runner is Docker and it answers (false with `--fake`); `ai`: an AI key is set; `bucket`: uploads go through the bucket (`OOM_UPLOAD_S3_*` set, see "Uploads through a bucket"), and the screen shows the bucket's drop zone instead of the multipart form; `support_url`: `OOM_SUPPORT_URL`, where the screens send a person for help (null: no link); `source_url`: `OOM_SOURCE_URL`, where this version's source is, the link at the bottom of every screen |
| `GET /version` | | `{"version": "0.1.0", "commit": "<40 hex>"}`, no auth: the commit the image was built from (build arg `GIT_SHA`), `null` without it |
| `GET /api/me` | | `{"mode": "oidc" or "local", "sub", "email", "name"}` |
| `GET /api/jobs` | | `{"jobs": [...]}`: the caller's own jobs, newest first |
| `POST /api/jobs` | multipart, field `file`: the backup zip | `201` the job. Written to the job's folder while it arrives |
| `POST /api/uploads` | | `{"token", "endpoint": "/api/uploads/<token>/s3", "max_bytes"}`: a token for one backup into the bucket, for the caller only, 10 GiB, 24 hours. `409 too_many_jobs` when the caller has 3 open jobs; `404 no_bucket` without a bucket |
| `POST /api/uploads/check` | `{"size": <bytes>}`: the file just chosen | `{"ok": true}`, or the refusal `from-upload` would give for that size now: `413 too_big`, `507 no_disk`, `409 too_many_jobs`. Nothing is made; the screen asks it before the upload starts. `404 no_bucket` without a bucket |
| `POST /api/uploads/{token}/s3/{put,create,part,list,complete,abort}` | the library's | the library's signing routes: a presigned URL per S3 request, which the browser sends to the bucket itself |
| `POST /api/jobs/from-upload` | `{"token", "key", "name"}`: the token, the object's key and the file's name, from the drop zone's `file-upload:done` | `201` the job. The object is copied from the bucket into the job's folder |
| `GET /api/jobs/{id}` | | the job (below) |
| `DELETE /api/jobs/{id}` | | `{"job": "<id>", "deleted": true}`: the job's containers and volumes and its folder (backup, copies, logs, result) are gone. Not while `running` or while the AI looks or chats (`409 wrong_state`) |
| `POST /api/jobs/{id}/target` | `{"target": "19.0", "edition": null}` | the job, `needs_code` or `ready`. Only versions in `targets`; an `edition` other than the backup's is `edition_change_not_yet`. The same target again changes nothing; another target sorts the apps again and removes the code given for them (it was for the other version): `report.code_reset` is then `{"target": "<the old target>", "modules": [...]}`, the apps whose code went. An app left out stays left out |
| `POST /api/jobs/{id}/apps/{module}/link` | | `{upload_url, curl, expires_at, afterwards}`: a link that takes one `PUT` of a zip with that app's code ("Signed links"), at most 200 MB, and answers `201 {job, module, state}` or the refusals of the route above |
| `POST /api/jobs/{id}/reuse` | `{"from_job": "<id>"}`, a finished job of the same person | the job, answered as that one was: its target, the apps left out, the code given (a copy of what was tested) and its approved fixes. An app that is new in this backup stays `needs_code`. `other_backup` for another version or edition, `same_job`, `wrong_state` when that job is not finished |
| `POST /api/jobs/{id}/apps/{module}` | multipart `file` (a zip of the module, at most 200 MB), or `{"github": "https://github.com/o/r@19.0"}` (`http://` or no scheme is read as `https://`; another host is `not_github`), or `{"leave_out": true}` | the job |
| `POST /api/jobs/{id}/start` | `{"target": "19.0"}`, optional: the target the screen showed | the job, `running`; another target than the job's is `target_changed`; `checking`, `check_not_passed` as above |
| `POST /api/jobs/{id}/retry` | | the job, `ready` or `running` (see Job states); from `needs_fix` always `running` |
| `POST /api/jobs/{id}/fixes/{fix}/approve` | | the job, `running`: the fix joins the recipe and the hop runs again from its snapshot |
| `POST /api/jobs/{id}/fixes/{fix}/reject` | | the job, still `needs_fix`; the proposal is gone |
| `POST /api/jobs/{id}/chat` | `{"text": "..."}` | `{"answer": "...", "job": {...}}`. When the person asks for a change and the AI proposes one, it is the job's `proposal`, waiting for approve or reject. Only on a job in `needs_fix`, `failed` or `gave_up` (`wrong_state`); one chat at a time (`ai_busy`) |
| `GET /api/jobs/{id}/report` | | `{"job", "state", "error", "report"}` |
| `GET /api/jobs/{id}/log?hop=16.0 to 17.0&lines=200` | | `text/plain`: the last lines (at most 2000) of a hop's log (default: the hop the job is at), quoted values taken out line by line; `no_log` when there is none |
| `GET /api/jobs/{id}/result` | query `mode`: `test` (when left out) or `live` | the upgraded zip (`<name>-odoo19-test.zip`, `<name>-odoo19-live.zip`), once `done` or `needs_review` ("Test copy or go live"); `422 bad_mode` for another word |
| `POST /api/jobs/{id}/handover` | query `mode`: `test` or `live`, required (`422 mode_needed`) | a signed link to the upgraded zip, for the program that builds a server from it ("Signed links"); only the job's owner, only once `done` or `needs_review` (`409 wrong_state`) |
| `PUT /api/links/upload/{token}` | the backup zip itself, no multipart | `201`, "Signed links" |
| `GET /api/links/result/{token}` | | the upgraded zip, "Signed links" |

The job, as `GET /api/jobs/{id}` answers it:

```json
{
  "id": "3f9a0c1b2d4e", "filename": "acme.zip", "source": "16.0",
  "edition": "community", "modules": 84, "state": "needs_fix",
  "target": "19.0", "mode": "test",
  "hops": ["16.0 to 17.0", "17.0 to 18.0", "18.0 to 19.0"],
  "hop": "17.0 to 18.0", "done_hops": ["16.0 to 17.0"], "step": [2, 3],
  "apps": [{"module": "x_custom_quote", "kind": "other", "state": "found",
            "source": "https://github.com/o/r@19.0", "version": "19.0", "detail": "", "was": ""}],
  "error": {"reason": "hop_failed", "detail": "<the error in a few words>",
            "hop": "17.0 to 18.0", "log_tail": "<last lines of the hop's log>"},
  "tries": {"17.0 to 18.0": 0},
  "report": {"not_analysed": [], "hops": [{"hop": "16.0 to 17.0", "ok": true, "seconds": 812.4, "log": "<path>", "own_steps": []}],
             "agent": {"busy": false, "calls": [{"tool": "query", "sql": "SELECT ...", "is_error": false}]},
             "approvals": [{"fix": "a1b2c3d4", "door": "screen", "sub": "<sub>", "at": "<iso time>"}],
             "check": {"ok": true, "checked_at": "<iso time>"},
             "result": {"test": {"size": 734003200, "sha256": "<64 hex>"}, "live": {"...": "..."}},
             "run_seconds": 1624.8, "checks": [{"n": 7, "name": "...", "ok": true, "detail": ""}]},
  "chat": [{"role": "person", "text": "..."}, {"role": "ai", "text": "..."}],
  "proposal": {"id": "a1b2c3d4", "hop": "17.0 to 18.0", "when": "pre", "kind": "sql",
               "body": "...", "why": "...", "by": "agent", "approved": false,
               "effect": "...", "runs": "..."},
  "problems": [],
  "fixes": [], "ai": true, "targets": ["19.0", "18.0", "17.0"], "retryable": false,
  "checking": false, "delete_at": "<iso time>",
  "ai_cost_eur": 0.0, "created_at": "...", "updated_at": "..."
}
```

`apps[].kind` is `oca` (its release on PyPI), `theme` (one of Odoo's own
website themes, from https://github.com/odoo/design-themes at a pinned
commit; `source` is that repository `@` the commit) or `other` (the person
gives its code). The first two are `found` from the start and fetched when the
run starts; a theme that cannot be fetched then is `open_app_fetch_failed`.
The code of Pantalytics' own open apps (`data/ours.json`) is taken when the
target is picked, from the target's branch of their public repository: `other`
and `found`, `source` the repository `@` the branch. The platform needs no
change: it puts a GitHub `source` on the new server as any other.

`apps[].was` is the app's name in the backup when a hop renames it
(`spreadsheet_dashboard_purchase` is OCA's `spreadsheet_dashboard_purchase_oca`
from 18.0 on); `module` is then the new name, the one its code must have.
A fix, in `proposal`, `fixes` and the answer of `migrate_propose_fix`, says
what it does: `effect` is a sentence made from the fix itself, not from the
AI's `why` ("Uninstalls sale, and every app that needs it, and deletes their
data."), and `runs` the exact text that runs (`""` for a `skip`). Both are
for the person who says yes. A fix with a character that a screen does not
show, or shows in another order (zero width, bidi, a blank that is not a
space), is refused with `hidden_text`.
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
`report.hops[].own_steps` names our own standard steps this job runs around
OpenUpgrade on that hop (docs/deviations.md); a `skip` fix leaves one out for this job.
`report.approvals` says who said yes to which fix: `door` is `screen` (a
session, or local use), `api` (a bearer token) or `mcp`, `sub` the person.
`delete_at` is when the job goes: 7 days after it was last touched
(`updated_at`: made, or saved on a state change, a fix or a chat), whatever
its state. The worker removes it as `DELETE` does (folder with backup and
result zip, containers, volumes) at startup and then every hour; a job
`running` or being checked at that moment waits for the next round.
`retryable` is true on a `failed` job that `retry` takes. `checks` is the
quality test (docs/plan.md section 5), in the order they ran, each with its
number `n` (1 to 10, 13 and 14); `ok: null` means not run
(`detail` "not run in v1") or not finished
(`detail` `check_timeout`, `check_failed` when its query stopped on an error, or
`check_too_big` when so much differs that it cannot be read).
Checks 9, 13 and 14 also have `attention`, a list of what a person has to look
at in the new Odoo: `{"what": "Automation rule \"Call back\"", "where":
"Settings, Technical (with developer mode on), Automation, Automation Rules",
"detail": "It uses the field mobile (of res.partner), not in the new version.",
"stops": true}`. `stops` true: it does not work until somebody mends it, and
the check fails. False: it was adjusted or switched off so that its screen
opens, or something went with the new version. The names are the customer's
own. `first` true, with a `list` of sentences: it changes what the person files or
pays (a tax that goes to another box of the VAT return), so it is shown whole, above
the download, and not among the rest. `detail` of a check still has only counts, model names and ids.

*Platform change that follows.* The platform shows `attention` beside the
failed checks, with `first` above the download and then `stops` first, wherever it shows `problems`. It must not
count on ten checks or on their place in the list: a check is found by `n`.

### Signed links

Two links that carry their own permission: no bearer, no cookie, whoever
holds the link may use it. The token is a payload with an expiry and its
HMAC-SHA256, signed with a key derived from `OOM_SESSION_SECRET` (random per
process in local mode), a different key per kind: an upload link is no
result link, and neither is a session. The base is `OOM_BASE_URL`, never a
request header (in local mode the address the caller used). Every answer
under `/api/links/`, and the handover's, has `Cache-Control: no-store`. This
server's own access log shows `/api/links/upload/<token>`, never the token;
a proxy in front logs what it is told to (docs/deploy.md).

**Upload link**, from the MCP tool `migrate_upload_link`: for a backup on
the person's own computer. The person sends the file; it never goes through
the AI. The tool answers:

```json
{
  "upload_url": "https://migrate.example.com/api/links/upload/<token>",
  "page_url": "https://migrate.example.com/",
  "curl": "curl --globoff -T backup.zip https://migrate.example.com/api/links/upload/<token>",
  "expires_at": "<iso time>",
  "afterwards": "<what the person does, which of the two ways, and what comes next>"
}
```

`PUT` with the zip as the body (`curl -T`), with a `Content-Length` or
chunked. The link is for that person only, must be started within 15
minutes and takes one upload: it is used up once the server starts to take
the bytes, also when the upload then breaks off or the zip is refused
(`409 link_used`; ask for a new link). What is refused before that
(`too_many_jobs`, `no_disk`, a `Content-Length` over the cap) leaves it
usable. A restart of the server ends every upload link (`bad_link`), so a
used one never works again. From there it is `POST /api/jobs`: the 10 GiB
cap while it streams, the same refusals, the check in the background, the
job owned by that person. The answer is `201`:

```json
{"job": "3f9a0c1b2d4e", "state": "uploaded", "checking": true, "error": null,
 "next": "<one sentence: what to do now>"}
```

`state` is `failed`, with `error`, for a backup v1 does not upgrade.

The PUT always goes through this server, with a bucket too: one plain `curl`
cannot send more than 5 GiB to a bucket nor hold it to a cap, and would need
a second call to make the job. So it needs a proxy that lets the body
through: a reverse proxy or CDN with a body limit refuses a larger file
itself (usually `413`, not in our JSON). This server cannot see that limit;
the tool says so and points to `page_url`, the upload screen, which with a
bucket sends the file in parts past the proxy. Without a bucket the screen
meets the same limit.

**Same version** (docs/spikes/same_version.md). A Community backup that is on
19.0 already is a job like any other: `targets` is `["19.0"]`, its apps need
their code for 19.0 or are left out, the check after upload and the filestore
are asked for as always. `hops` is one step, `Same version`: the apps left out
go, Odoo 19.0 loads the database once with the code of every app, and only the
apps not from Odoo are updated, to the code given; Odoo's own are not, so
what the customer changed in a standard view stays. An installed app without
code stops the step (`needs_fix`, the log says `no code for: <app>`). The
report, checks 1 to 8, `report.result`, both result zips and
the handover are the same as after an upgrade. There is no
`report.community`, `source` and `target` are both `19.0`.

*Platform change that follows.* A Community Odoo on the version the platform
hosts can go through Migrate. Today the platform sees it as not migratable:
where it decides whether to offer Migrate (`can_migrate`) and in its check
before a move (`migrate_check`, verdict `ready`). Both must send it along the
same route as an older one: a backup in, the job, a server from the handover.
It must also stop reading `error.reason` `same_version`, which no job gets any
more, and a progress text made from `hops` must know `Same version`, which is
no `<from> to <to>`.

**Enterprise backups** (docs/enterprise.md). The job's `edition` is what came
in; the result is always Community. `hops` starts with `Enterprise to
Community` and ends with `Community to open apps`; the target is 19.0 only.
`report.enterprise` is `{"modules", "needs"}` (`needs`: other modules that
depend on Enterprise's). `report.community.apps` is there once the target is
picked: `[{"app", "verdict", "install", "note"}]`, `verdict` one of
`replaced` (an open app, with the data), `partly`, `lost` (data exported
only), `not_needed`. Once done it also has `installed` (`[{"name", "version",
"repo", "commit"}]`), `remarks` (sentences for the person: what has no place in
the open apps, or has to be set or switched on by hand), `python` (pinned packages), `tables` (`{"table",
"module", "kind", "rows", "carried"}`), `views`, `custom_fields`,
`selections`, `files`, `links`, `files_missing`, `messages`, `ratings`,
`notes` and `left_behind` (`{"size"}`).

- `views`: `[{"id", "model", "what", "app", "name"}]`, the views that are not
  as they were, each with its whole old text in the zip (`app`: whose view it
  is, empty for the customer's own). `what` is one of `adjusted` (a part
  that no longer fits is out), `switched off`, `went with Enterprise`, `put
  back to the standard view` (a view of Odoo that somebody edited by hand; the
  version hops wrote the new version's over it) and `not in the new Odoo`.
- `files`: files in the zip, also those of a field, of a column and those kept
  in the database. `links`: attachments that are an address, in `files.csv`.
  `files_missing`: the backup names them, its filestore has not got them.
- `messages`, `ratings`: how many are in the zip, field changes included.
- `notes`: `[{"what", "n"}]`, counts of what is not in the zip or may have
  changed. `what` is a code, not a sentence: `rows:<table>` (rows that went
  with what they stood on), `left:<model>`, `server_actions`, `followers` (of
  records that did not come along) and `edited:<model>` (menus, actions and
  access rights of a module that a person changed: the update of the modules
  may have written the module's own over them). No screen shows it.

`GET /api/jobs/{id}/left-behind` is the zip with what is not in the result
(`404 no_left_behind` when there is none). Code added for an app that still
depends on an Enterprise module is refused with `422 needs_enterprise`; a
target with `"edition": "enterprise"` with `422 edition_change_not_yet`.
`open_app_fetch_failed`: a repository or package of an open app could not be
fetched (a retry can help); `open_app_missing`: it has no pin, or the module
is not in it. `left_behind_refused`: what the last step left as its zip is
not one regular file, or over 100 GiB; it is never copied or served then.

**Changed views of a Community backup.** A version hop writes the new version's
text over Odoo's own views, also over one that somebody changed by hand. After
a job with a version hop `report.community` is `{"views", "left_behind"}`:
`views` as above, with `what` `put back to the standard view`, `may have been
changed by hand, is the standard view now` (Odoo's own mark is not on it, and a
person wrote it last) or `not in the new Odoo`, and `left-behind` is the zip with the old text of each (`null` and
`404` when there is none). `views_unknown` (a reason) is there when the
comparison itself could not run. Nothing is put back: the change was made on
another version's view (docs/spikes/edited_views.md).

**Test copy or go live.** A run ends with the finished database twice, and the
person chooses at the end, as often as wanted, without another run:

- `test`, a test copy, what the doors for a person give when nothing is said.
  Odoo's own `neutralize` ran on it (the `data/neutralize.sql` of every
  installed module, the open apps' and the customer's included), then ours for
  what that leaves (`runner/testcopy.sql`): mail servers, incoming mail,
  scheduled actions, payment providers (also off the website) and webhooks are
  off, the passwords and keys of those are out, the scheduled action that reports the
  database to Odoo S.A. does nothing, and Odoo shows its own banner,
  on the login page too. A copy on which something is still on is never handed
  out: the run ends `failed` with `test_copy_failed`.
- `live`, to go live with: as it was in the backup. What starts again in it is
  in `report.result.live.starts`.

`report.result` is `{"test": {"size", "sha256"}, "live": {"size", "sha256",
"starts", "was_test_copy"}}`. `starts` counts `mail_servers`, `incoming_mail`,
`scheduled_actions`, `payment_providers`, `webhooks` and `waiting_emails` (a
kind whose app is not installed is left out). `was_test_copy`: the backup was
marked as a test copy by Odoo itself, and the live result still is.

Both are the whole database, so both are secret. In the test copy too: the
users' password hashes, two-factor secrets and API key hashes, sign-up and
portal links, `database.secret`, saved payment tokens, keys of apps that have
no `neutralize.sql`, and what somebody typed into a system parameter. In the
live result: everything the backup had.

**Handover link**, from `POST /api/jobs/{id}/handover?mode=` or
`migrate_handover`: for the program that fills a new Odoo server with the
result. It answers:

```json
{
  "url": "https://migrate.example.com/api/links/result/<token>",
  "filename": "acme-odoo19-live.zip",
  "mode": "live",
  "starts": {"mail_servers": 1, "scheduled_actions": 34, "payment_providers": 2},
  "problems": [],
  "size": 734003200,
  "sha256": "<64 hex, or null>",
  "version": "19.0",
  "edition": "community",
  "apps": [{"module": "x_custom_quote", "kind": "other", "version": "19.0.1.0",
            "source": "https://github.com/o/r@19.0"}],
  "enterprise": [],
  "python": ["pkg==1.2.3"],
  "left_behind": {"url", "filename", "size"},
  "expires_at": "<iso time>"
}
```

`mode` is `test` or `live`, always said by the caller: a server is built from
one of the two on purpose (`422 mode_needed`). `starts` is what starts again
(`{}` for `test`), `problems` the checks that failed or did not finish.

`GET url` streams exactly that zip of that job, and nothing else. It is
valid 2 hours and **not** single use: building a server takes a while and a
download may be tried again (`Range` works). Every other method is `405`.
It dies earlier when the job is removed (`404 no_job`), by hand or at its
`delete_at`; `expires_at` is the earlier of the two. A download that already
runs is finished. `sha256` is made when the zip is packed. `apps` are the
apps not from Odoo that are in the database: the new server needs their
code. One of Odoo's own website themes is among them with `kind` `theme` and
`source` its repository at a commit. An app whose code the person gave as a
zip has `source` `zip` and `code`, `{"url", "filename", "size", "sha256"}`: a
link of the same kind to a zip with that one module's folder at its top, as it
was checked and run. After an Enterprise backup the open apps are among them, `kind` `open`
and `source` a repository at a commit; `enterprise` names the Enterprise
modules the backup had and the result does not (`[]` for a Community backup); `python` is what they need installed;
`left_behind` (else `null`) is a second link, to the zip with what is not in
the result, for the person. The zip holds the whole database, so the link is a secret: fetch it,
do not show or store it.

*Platform change that follows.* For an Enterprise backup the platform attaches
the repositories in `apps` at their commit, installs `python`, stops refusing
the job for its `edition`, and gives the member `left_behind`. It calls
`migrate_handover` (or the route) with the member's own bearer when the
member asks for a server from a job, fetches `url` server side, compares
`size` and `sha256`, and never logs the link. `migrate_upload_link` and
`migrate_handover` need nothing else where it forwards every `migrate_*`
tool; where it keeps a list of them, both join it.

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
   prefix `jobs/<the first 16 hex of sha256(sub)>/`, 10 GiB, 24 hours. All of
   a person's tokens share that prefix, so the 10 GiB is what they may hold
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
| `migrate_upload` | `url` (a public https link the worker can GET) or `data_base64` (at most 64 MiB of text, else `too_big`: send a url); `filename` | `POST /api/jobs`. The link's host must resolve to public addresses only (no private, loopback, link-local or reserved address), checked again on each redirect (at most 3), else `bad_url`; any other failure to download is `fetch_failed`; over 10 GiB is `too_big`. At most 2 downloads by link at a time on a worker, a third is `busy` (try again in a few minutes); `too_many_jobs` as for the route |
| `migrate_upload_link` | `filename` (default `backup.zip`) | a link and a `curl` line with which the person sends a backup from their own computer ("Signed links"); `too_many_jobs` as for the route |
| `migrate_status` | `job` | `GET /api/jobs/{id}` |
| `migrate_set_target` | `job`, `target` (default `19.0`), `edition` | `.../target` |
| `migrate_add_code` | `job`, `module`, `github` or `leave_out` (uninstalls the app and deletes its data) | `.../apps/{module}` |
| `migrate_code_link` | `job`, `module` | `.../apps/{module}/link`, for a zip on the person's own computer |
| `migrate_reuse` | `job`, `from_job` | `.../reuse` |
| `migrate_start` | `job`, `target` (optional, the version expected) | `.../start`. While the backup is checked it is `checking` (poll `migrate_status` until `checking` is false, then start again); `check_not_passed` when the check failed |
| `migrate_retry` | `job` | `.../retry`, on `failed` with `retryable` and on `needs_fix` |
| `migrate_read_log` | `job`, `hop` (default: where the job is), `lines` | the last lines of the hop's log, redacted line by line (quoted values out, names kept) |
| `migrate_query` | `job`, `sql`, `db` (`work` or `ref`) | one read-only `SELECT` or `WITH` statement, the same rule as the AI's (`runner/readonly.py`); at most 20 rows, each value cut at 200 characters; not while `running` |
| `migrate_propose_fix` | `job`, `when` (`pre`/`post`), `kind` (`sql`/`uninstall`/`rename`/`skip`), `body`, `why` | a fix for the hop the job stopped at, not yet approved |
| `migrate_approve_fix` | `job`, `fix_id` | `.../fixes/{fix}/approve`, only after the person said yes; recorded with `door: mcp` |
| `migrate_report` | `job` | `.../report`, the same `{job, state, error, report}` |
| `migrate_handover` | `job`, `mode` (`test` or `live`, required: ask the person) | `.../handover`, the same answer and refusals |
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
| `test_copy_failed` | Every hop passed, but the test copy could not be made quiet: Odoo's `neutralize` failed, or something could still send or charge afterwards; the sentence says what. Neither result is handed out |
| `result_from_older_version` | Finished before there was a choice between a test copy and going live; its one zip is gone. Retryable: the run starts afresh from the backup |
| `no_subscription_code` | Enterprise database without `database.enterprise_code` in `ir_config_parameter`; Odoo's service would refuse it |
| `odoo_refused` | Odoo's upgrade service did not accept the request (subscription, contract, or its own error, quoted) |
| `odoo_failed` | Odoo's upgrade service accepted the request and reported a failed upgrade |
| `push_failed` | The result link refused the upgraded zip |

### Crons and mail servers

From the restore on, every `ir_cron`, `ir_mail_server` and `fetchmail_server`
row is off, before any Odoo process starts on the database, and Odoo runs with
`--workers=0 --max-cron-threads=0`, on a network without a way out and with a
mail server that is not there. At the end exactly the rows that were on in the
backup are on again, in the result to go live with; the test copy is made from
that one and has them off ("Test copy or go live").

### What the worker never does

- Store or log the subscription code. It is read from the database itself
  when Odoo's script asks for it, and never sent to the platform.
- Send anything anywhere but the two links and, for Enterprise, Odoo's
  upgrade platform (`upgrade.odoo.com`), which Odoo's own script talks to.
- Keep anything once the server is destroyed.

## Contract changes

- 2026-12-24, the last run and own code: an app with `source` `zip` has `code`
  in the handover, a link to its code. New: `POST /api/jobs/{id}/reuse` and
  `migrate_reuse`, which answer a newer backup as a finished job was, and
  `report.answers_from`, the id of that job. An entry of `report.approvals` made
  that way has `from`. Also new: `POST /api/jobs/{id}/apps/{module}/link` and
  `migrate_code_link`, a link for one `PUT` of an app's code as a zip. *Platform change that follows.* Fetch `code.url` server
  side, compare `size` and `sha256`, never log the link, and put the module on
  the new server before the data. For going live with today's data, call
  `migrate_reuse` on the new job in place of `migrate_set_target`; on `no_job`
  (the earlier one is past its days) or `other_backup`, `migrate_set_target`,
  and the questions are asked again.

- 2026-12-23, limits: a query whose answer is over 1 MiB is `query_too_big`
  (it was held whole). A job's network has no address of the host on it where
  Docker is 28 or newer. No platform change follows; the worker image of the
  platform needs Docker 28 for the second. On a full disk a job ends `failed`
  with `no_disk` and never stays `running`; a call whose change cannot be saved
  is `507 no_disk`, and works again once there is room.

- 2026-12-23, what a fix does: a fix has `effect` and `runs`, and
  `hidden_text` refuses one with characters nobody sees. *Platform change that
  follows.* Where the platform shows a proposal, show `effect` and `runs`
  beside `why`, before the yes.

- 2026-12-23, test copy or go live: every run ends in two results. New: `mode`
  on `GET /api/jobs/{id}/result` (default `test`), on
  `POST /api/jobs/{id}/handover` and on `migrate_handover` (required there,
  `mode_needed`, `bad_mode`), the handover's `mode`, `starts` and `problems`,
  the file names `-test` and `-live`, the reasons `test_copy_failed` and
  `result_from_older_version`. Changed: `report.result` is `{"test", "live"}`.
  Gone: `report.schedules`. Until now there was one zip, with mail servers and
  scheduled actions off but payment providers and webhooks as they were.
  *Platform change that follows.* Where a server is made from a job, ask the
  member which of the two (a new customer server: `live`, a staging: `test`),
  show `starts` before `live`, and send `mode`; without it the call is now
  `422 mode_needed`. A test copy must not be switched on afterwards by the
  platform's own set-up: it leaves mail servers and scheduled actions alone.

- 2026-12-23, a check that failed: a job whose quality check failed or did not
  finish ends as `needs_review`, no longer as `done`; `problems` names the
  checks. *Platform change that follows.* Treat `needs_review` as finished:
  stop polling, show `problems` in place of "ready", and take the result only
  after the member said so.

- 2026-12-23, try again: `POST /api/jobs/{id}/retry` and `migrate_retry` also
  take a job on `needs_fix`, whose `retryable` is now `true` (it was always
  `false`). *Platform change that follows.* A screen or a text there that
  offers a retry on `failed` only offers it on `retryable`, whatever the
  state.

- 2026-12-23, views changed by hand: a Community job with a version hop has
  `report.community` with `views` and `left_behind`, and serves
  `left-behind`; the handover's `left_behind` can be there without
  `enterprise`. Every view has `app` and `name`. *Platform change that
  follows.* A screen there that takes `report.community` or `left_behind` for
  "this was Enterprise" reads `edition` instead.

- 2026-12-23, Odoo's own themes: an app has the new `kind` `theme` with
  `state` `found`; it was `other` with `needs_code`, and Odoo's own code for it
  was refused (`wrong_version`). *Platform change that follows.* A server built
  from the handover attaches the repository of such an app at its commit, the
  way it does for `kind` `open`.

- 2026-12-23, what Enterprise leaves behind: `report.community` also has
  `links`, `files_missing` and `ratings`, `notes` is written down, `views`
  has two more words in `what` (`put back to the standard view`, `not in the
  new Odoo`), and a run can end with `left_behind_refused`. No platform change
  follows: the platform reads none of them.

- 2026-12-23, same version: a Community backup of 19.0 is taken (it ended
  `failed` with `same_version` at upload; that refusal is gone, the check's
  path of that name stays and is ready). New: the step `Same version` in
  `hops`. The platform change that follows is under "Same version".

- 2026-12-23, Odoo's own modules: which modules are Odoo Community's is read
  from Odoo's repository, no longer from OpenUpgrade's lists alone. The
  check has a new step status `dropped`; it was `not analysed`,
  `Nothing to do` or `unknown`. A module Odoo dropped before the target is
  now in the job's `apps` (code to add, or left out) and its `detail` says
  which version dropped it; it stayed `to upgrade` and failed quality check
  8. A module of Odoo's that OpenUpgrade does not list needs no code any more
  and is in `report.not_analysed`. *Platform change that follows.* None: the
  shapes are the same; a list of step statuses there gets `dropped`.

- 2026-12-23, Enterprise in, Community out: an Enterprise backup of 16.0 to
  19.0 is taken (it was `enterprise_not_yet`). New: the hops `Enterprise to
  Community` and `Community to open apps`, `report.enterprise`,
  `report.community`, `GET /api/jobs/{id}/left-behind`, the check's path
  `enterprise_to_community`, the reasons `needs_enterprise`,
  `open_app_fetch_failed`, `open_app_missing` and `no_left_behind`, and in
  the handover `enterprise`, `python`, `left_behind` and apps of kind
  `open`; its `edition` is always `community`. The platform change that
  follows is under "Signed links".

- 2026-12-22, signed links: the MCP tools `migrate_upload_link` and
  `migrate_handover`, the routes `POST /api/jobs/{id}/handover`,
  `PUT /api/links/upload/{token}` and `GET /api/links/result/{token}`, the
  reasons `bad_link`, `link_used` and `method_not_allowed`, and
  `report.result`. The platform change that follows is under "Signed
  links": it fetches the handover link to fill a new server.

- 2026-12-22, jobs expire: every job, whatever its state, is removed 7 days
  after it was last touched (not while running or being checked); the job
  has `delete_at`, and `migrate_status` shows it. No platform change
  follows: MCP Pro forwards `migrate_*` as they are.

- 2026-12-22, the check after upload: new reasons `checking`,
  `check_not_passed` and `check_timed_out` (retryable), `report.check` and
  the job's `checking`. The MCP tools are the same. No platform change
  follows: MCP Pro forwards `migrate_*` as they are.
- 2026-12-22, consent removed: the same day's consent checkbox before the
  first start (`consent_needed`, the start body's `consent`,
  `report.consent`, the job's `consent`) is gone. The terms of service a
  person accepts at sign-up already cover it, and it kept an AI from
  starting a job over MCP. A job that already holds `report.consent` keeps
  it; nothing reads it. No platform change follows.
