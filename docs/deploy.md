# Running the migrate server as a container

One always-on server runs the tool, the API and MCP (`serve`), behind a
reverse proxy that ends TLS, with OIDC sign-in (API.md, "Auth"). The image
holds the Docker command but no Docker daemon: the job containers (Odoo,
PostgreSQL) run on the host's daemon, reached through its socket.

For yourself or a small team, with one password instead of OIDC, start with
[self-host.md](self-host.md): the same container through `compose.yaml`.

The image: `ghcr.io/pantalytics/odoo-open-migrate:<commit>` (also `:main`
for the latest main, and `:<tag>` for a release tag), built by
`.github/workflows/image.yml` on every push to main and on tags.

## What the server needs

- **Docker** on the host, with the socket at `/var/run/docker.sock`.
  Mounting the socket gives the container control over the host's Docker,
  which is as good as root on the host: run nothing else on that server
  that this should not reach.
- **Disk.** Count about **10 times the largest backup** you will take, on
  the disk that holds both the jobs folder and Docker's data root
  (`/var/lib/docker`). The jobs folder holds the uploaded zip, the apps'
  code, the logs and the result zip; Docker's volumes hold the job's
  PostgreSQL and its filestores (the restored copy, the working copy and a
  snapshot per hop, the filestores as hard links). The upload and the start
  are refused with `no_disk` when the jobs folder's disk has less than the
  zip's size times 3 plus the number of hops. Jobs do not pile up: each
  one, with its zips and volumes, is removed 7 days after it was last
  touched (at startup and then every hour; a running job waits), so the
  disk does not fill.
- **Outbound HTTPS** to the image registry (`mirror.gcr.io` unless
  `OOM_IMAGE_PREFIX` says otherwise), `github.com` (OpenUpgrade, apps' code),
  `pypi.org` and `files.pythonhosted.org` (OCA apps), `api.anthropic.com`
  (the AI) and the OIDC issuer. The job containers themselves get no way
  out (an internal Docker network).
- **Docker 28 or newer**, so that a job cannot reach the host either ("What a
  job can reach").

## Same paths on the host and in the container

The runner starts the Odoo containers with **bind mounts** of folders it
sees under the jobs folder (the apps' code) and the cache folder (the
OpenUpgrade checkouts), by their path in this container. The host's daemon
reads that path on the host. So both folders must be mounted at the **same
absolute path** on the host and in the container. The image uses
`/var/lib/oom/jobs` and `/var/lib/oom/cache`; keep those on the host too.

A folder of this package itself is not on the host, and Docker mounts an empty one there without
a word. So what a hop needs of ours (`keep/oom_keep`) is copied into the job folder first, and a
hop where it did not load failed.

`serve` proves it at startup: it writes a file in each folder and reads it
back through the daemon. A folder the daemon sees elsewhere stops `serve`
with `mount_mismatch` (exit 2), before it takes any upload.

The container runs as uid 10001 (user `oom`). Give it the host folders:

```bash
sudo mkdir -p /var/lib/oom/jobs /var/lib/oom/cache
sudo chown -R 10001:10001 /var/lib/oom
```

## The docker socket's group

The socket belongs to the host's `docker` group, whose id differs per
host. Add that group to the container with `--group-add`:

```bash
stat -c %g /var/run/docker.sock   # for example 998
```

Without it, `serve` stops with `docker_missing` (permission denied on the
socket).

## Settings

Put them in an env file readable by root only (`--env-file`); the secrets
come from your secret store, never from the image. "Needed" is for sign-in
through OIDC; with one shared password only `OOM_BASE_URL` is
needed and `OOM_SESSION_SECRET` is optional.

| Variable | Needed | What |
|---|---|---|
| `OOM_OIDC_ISSUER` | yes | The issuer URL, for example `https://id.example.com` |
| `OOM_OIDC_CLIENT_ID` | yes | This app's OIDC client |
| `OOM_OIDC_CLIENT_SECRET` | yes | Its secret |
| `OOM_SESSION_SECRET` | yes | At least 32 characters; signs the session cookies |
| `OOM_BASE_URL` | yes | The public URL, `https://migrate.example.com`. Sign-in redirects, the `Secure` cookie and the MCP resource are built from it, never from a request header |
| `OOM_OIDC_AUDIENCE` | yes | A value the bearer tokens' `aud` must hold; for Zitadel, the project's id |
| `OOM_OIDC_ALLOWED_ORGS` | no | Comma-separated Zitadel organisation ids whose people may in (`not_allowed` for the rest). Unset: everyone the issuer signs in |
| `ANTHROPIC_API_KEY` | no | Turns the AI on; without it a failed hop shows its error and no fix |
| `OOM_AI_CAP_EUR` | no | The most the AI may spend per job, in euros, above 0. Default 25 |
| `OOM_TRUSTED_PROXIES` | no | Comma-separated addresses or networks of the reverse proxy; only their `X-Forwarded-For` and `X-Forwarded-Proto` count. Default none: the headers are ignored. `*` is refused |
| `OOM_PASSWORD` | no | Instead of the `OOM_OIDC_*` settings, never beside them (`two_sign_ins`): one shared password, 12 characters or more (API.md, "Auth"). Secret |
| `OOM_PASSWORD_FILE` | no | Or the file in the container that holds it, such as a Docker secret |
| `OOM_API_TOKEN` | no | With the password: the bearer token for the API and MCP, 32 characters or more. Secret |
| `OOM_CACHE_DIR` | no | The cache, an absolute path. The image sets `/var/lib/oom/cache` |
| `OOM_IMAGE_PREFIX` | no | Where Odoo's and PostgreSQL's images come from. Default `mirror.gcr.io/library` |
| `OOM_JOB_MEMORY` | no | The memory of each job container (the job's PostgreSQL and each Odoo run), as Docker writes it: `12g`, `8192m`; at least 1g. Swap is held to the same, so a container that runs out is stopped rather than swapping. Default `12g` |
| `OOM_JOB_CPUS` | no | The CPUs of each job container, above 0, at most the host's (a larger number counts as all of them). Default 6 |
| `OOM_JOB_RUNTIME` | no | The Docker runtime of every job container (the job's PostgreSQL, each Odoo run, the helpers that touch the backup): `runsc` (gVisor) in production. Unset: Docker's default runtime (runc). Start-up refuses a name the daemon does not list (`runtime_missing`) |
| `OOM_SUPPORT_URL` | no | A link the screens show as "Get help" when a run stops and there is no AI (https, or mailto:). Unset: no link |
| `OOM_SOURCE_URL` | no | Where the source of the version you run is, the link at the bottom of every screen (https). Default this repository; if you change the code, point it at yours (AGPL-3.0, section 13) |
| `OOM_UPLOAD_S3_ENDPOINT` | no | Uploads through a bucket (below): the S3 endpoint, `https://s3.example.com` |
| `OOM_UPLOAD_S3_REGION` | no | Its region, `eu-1` |
| `OOM_UPLOAD_S3_BUCKET` | no | The bucket, private, one per environment |
| `OOM_UPLOAD_S3_ACCESS_KEY` | no | The bucket's access key. Secret |
| `OOM_UPLOAD_S3_SECRET_KEY` | no | Its secret key. Secret |
| `OOM_UPLOAD_S3_PATH_STYLE` | no | `true` (default) or `false` for `https://<bucket>.<host>/` |

A value that is set but does not fit stops `serve` with its reason (exit 2):
`bad_cache_dir`, `bad_image_prefix`, `bad_ai_cap`, `bad_trusted_proxies`,
`bad_git_sha`, `bad_job_memory`, `bad_job_cpus`, `bad_job_runtime`, `bad_support_url`,
`bad_source_url`, `misconfigured` (some `OOM_UPLOAD_S3_*` set but not all), or one of the
sign-in reasons in API.md.

Every job container (the job's PostgreSQL and each Odoo run) runs with
`--pids-limit 4096`, `--memory` and `--memory-swap` from `OOM_JOB_MEMORY`,
`--cpus` from `OOM_JOB_CPUS`, `--security-opt no-new-privileges` and
`--cap-drop ALL` with only what its image needs added back (PostgreSQL:
CHOWN, SETUID, SETGID, FOWNER, DAC_OVERRIDE; Odoo: none), on an `--internal`
network, so one job cannot take the host down with it. Each Odoo run's log
keeps its first 256 MiB and its last 4 MiB. The backup is the customer's,
and so is whatever its dump runs: the restore runs as the database's owner,
never a superuser, behind psql's restricted mode and a filter
(docs/spikes/restore_isolation.md).

### What a job can reach

Only its own PostgreSQL. A job's network is `--internal`, so there is no way to
the internet, and it is made with `gateway_mode_ipv4=isolated` (and `_ipv6`), so
the host has no address on it. Without that last one a container reaches
whatever listens on every address of the host: SSH, an admin page, a database.
Measured on Docker 29.10 on 2026-12-23, with a web server on the host: reached
on a plain `--internal` network, refused on an isolated one.

Docker has that mode from version 28 on. On an older one the server starts with
a `WARNING` that says so. Update Docker, or drop what comes from Docker's
networks to the host itself (a job needs nothing there):

```bash
iptables -I INPUT -i br-+ -m conntrack --ctstate NEW -j DROP
```

That line also closes the host to other containers on networks of their own, so
check what else runs there first. A paused job keeps the network it was made
with; its containers get the closed one when it is started afresh.

### gVisor (`OOM_JOB_RUNTIME=runsc`)

gVisor is a kernel in user space: a process in a job container, root or
not, makes its system calls to gVisor's Sentry, not to the host's kernel, so
a kernel bug or a container escape needs a second one through gVisor. Since
release 20261214 the download is one `gvisor.tar.bz2` per architecture
(check its `.sha512`); `runsc` needs the `gvisor-bin/` folder from it next
to it, or containers fail with "sidecar gvisor_sentry not usable". Register
it in `/etc/docker/daemon.json` (`"runtimes": {"runsc": {"path":
"/usr/local/bin/runsc"}}`), `kill -HUP $(pidof dockerd)` to reload, check
with `docker run --rm --runtime runsc alpine uname -r` (it says `gvisor`),
then set `OOM_JOB_RUNTIME=runsc`. The server checks at start-up that the
daemon lists the runtime; `docker info` keeps listing one whose binaries
were removed, so the check proves the name only, not that it runs. A worker runs one job at a time;
size the host for two containers of that memory plus the server. Listening on anything
but loopback without OIDC or a password is `no_token`.

## The run line

```bash
docker run -d --name odoo-open-migrate --restart unless-stopped \
  --group-add "$(stat -c %g /var/run/docker.sock)" \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /var/lib/oom/jobs:/var/lib/oom/jobs \
  -v /var/lib/oom/cache:/var/lib/oom/cache \
  -p 127.0.0.1:8070:8070 \
  --env-file /etc/odoo-open-migrate.env \
  ghcr.io/pantalytics/odoo-open-migrate:<commit>
```

The image's command is
`python -m odoo_open_migrate serve --host 0.0.0.0 --port 8070 --jobs /var/lib/oom/jobs`.
The port is published on the host's loopback only; the reverse proxy on
the host forwards `https://migrate.example.com` to `127.0.0.1:8070`.
Through a published port, the container sees the proxy's requests come from
the Docker bridge's gateway (usually `172.17.0.1`): that is the address for
`OOM_TRUSTED_PROXIES`. When the proxy runs in a container on a shared
Docker network instead, name that network's range.

The reverse proxy must pass long uploads (backups up to 10 GiB) without a
body size limit or a short timeout. With a bucket the backup goes from the
browser to the bucket and the proxy only sees small signing calls.

The signed links under `/api/links/` (API.md, "Signed links") ask three
things of whatever stands in front, a reverse proxy or a CDN:

- **Let them through without a sign-in of its own.** The link is the
  permission; the one who uses it has no session here.
- **Pass the body and the time.** `PUT /api/links/upload/<token>` is a whole
  backup in one request, up to 10 GiB, also with a bucket; `GET
  /api/links/result/<token>` is a whole result. Do not buffer either. A CDN
  with a body limit refuses a larger backup itself, and only the upload
  screen with a bucket goes around it: to have `curl` work above that
  limit, let `/api/links/` reach the server without the CDN.
- **Keep the token out of its logs, and cache nothing there.** The token is
  in the path. This server hides it in its own access log and answers
  `Cache-Control: no-store`; the proxy's log is yours to set.

## Uploads through a bucket

Optional. With the five required `OOM_UPLOAD_S3_*` settings the browser
uploads the backup straight to an S3 bucket in parts, and the server signs
each request and then copies the file into the job's folder and deletes it
from the bucket (API.md, "Uploads through a bucket"). Without them `serve`
logs that uploads come in as multipart, as before. Put the two keys in the
env file from your secret store, as with the OIDC secret; the run line
above does not change. An upload link's `PUT` (`migrate_upload_link`) does
not use the bucket; it goes through the server.

The bucket is private and needs two rules, set once with the library's
`Bucket.ensure_rules`:

```bash
OOM_UPLOAD_S3_ENDPOINT=... OOM_UPLOAD_S3_REGION=... OOM_UPLOAD_S3_BUCKET=... \
OOM_UPLOAD_S3_ACCESS_KEY=... OOM_UPLOAD_S3_SECRET_KEY=... \
python -c 'from odoo_open_file_upload import Bucket
Bucket.from_env("OOM_UPLOAD_S3").ensure_rules(["https://migrate.example.com"], expire_days=2, abort_days=2)'
```

- **CORS** for the tool's own origin only (`OOM_BASE_URL`), so no other
  site's page can use the bucket from a browser.
- **Lifecycle**: objects expire and unfinished multipart uploads are
  aborted after 2 days. The server deletes what it copied; the rule removes
  what a closed tab or a crash left behind.

## Checks

- `GET /api/health`: `{"ok", "version", "docker", "ai", "bucket", "support_url", "source_url"}`, no sign-in. The
  image's `HEALTHCHECK` calls it.
- `GET /version`: `{"version": "0.1.0", "commit": "<40 hex>"}`, no sign-in;
  `commit` is the build arg `GIT_SHA` (`null` when the image was built
  without it). A deploy reads it to see the new image runs.

## What is persistent

| What | Where | Lose it and |
|---|---|---|
| Jobs: upload, code, logs, state, result | `/var/lib/oom/jobs` (host) | the jobs are gone |
| The job databases and filestores | Docker volumes `oom-<job>-pg`, `oom-<job>-data` | a job in `needs_fix` cannot rerun; done jobs keep their result zip in the jobs folder |
| OpenUpgrade checkouts | `/var/lib/oom/cache` (host) | fetched again on the next run |
| Pulled Odoo and PostgreSQL images | the host's Docker | pulled again |

The container itself holds nothing: replace it with a new image at any
time between jobs. A job that was `running` when the container stopped is
`failed` with `worker_restarted` when it is back (API.md, "Job states").

## Building the image yourself

```bash
docker build -t odoo-open-migrate:local --build-arg GIT_SHA="$(git rev-parse HEAD)" .
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  --group-add "$(stat -c %g /var/run/docker.sock)" \
  odoo-open-migrate:local docker info --format '{{.ServerVersion}}'
```

To try the screens without Docker or OIDC, on the host's loopback:

```bash
docker run --rm --network host odoo-open-migrate:local \
  python -m odoo_open_migrate serve --fake --host 127.0.0.1
```
