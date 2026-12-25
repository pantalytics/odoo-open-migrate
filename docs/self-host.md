# Host it yourself

The whole tool on your own Linux machine, for you or a small team that
shares one password. It is the same code as anywhere else, with nothing
left out.

## Before you start

- **A Linux machine of its own, with Docker Engine and the Compose plugin.**
  The server starts the job containers through the machine's Docker socket,
  and whoever has that socket is root on the machine. Do not put it beside
  something it should not reach. A laptop is fine to try it.
- **Backups hold the whole database**: customers, prices, invoices, mail,
  password hashes. So do the results. Treat the disk, the password and any
  handover link that way.
- **Disk:** about 10 times your largest backup, on the disk that holds both
  `/var/lib/oom` and `/var/lib/docker`, plus about 12 GB for the Odoo and
  PostgreSQL images of all versions.
- **Memory:** a run has two containers, PostgreSQL and Odoo, that may each
  use up to 12 GB. On a smaller machine set `OOM_JOB_MEMORY`, for example
  `4g`. A container that needs more than it may have is stopped, and the
  run stops with it.
- **Community out.** An Enterprise backup comes back as Community, with open
  apps for what they can take over ([enterprise.md](enterprise.md)). For that
  the server also fetches public repositories from github.com and packages
  from PyPI.

## Start

```bash
git clone https://github.com/pantalytics/odoo-open-migrate.git
cd odoo-open-migrate
sudo install -d -o 10001 -g 10001 /var/lib/oom /var/lib/oom/jobs /var/lib/oom/cache
(umask 077 && printf 'OOM_PASSWORD=%s\nDOCKER_GID=%s\n' \
  "$(openssl rand -hex 16)" "$(stat -c %g /var/run/docker.sock)" > .env)
docker compose up -d --build
grep OOM_PASSWORD .env
```

Open <http://localhost:8070> and sign in with that password. Use exactly this
address: another name for the same machine, such as `127.0.0.1`, is refused at
sign-in (`bad_origin`). When it does not open, `docker compose logs server`
says why in one line.

The first run also downloads the Odoo images and OpenUpgrade, so it takes
longer than the next ones.

The port is open on the machine itself only. From another computer, use an SSH
tunnel (`ssh -L 8070:localhost:8070 you@server`) or HTTPS, below.

## Settings

They go in `.env`, one per line; run `docker compose up -d` after a change.
Compose reads `$` in a value as a variable, so put a value with a `$` in single
quotes. The ones you may want:

| Variable | What |
|---|---|
| `OOM_PASSWORD` | The password, 12 characters or more. A new one signs everyone out |
| `OOM_JOB_MEMORY`, `OOM_JOB_CPUS` | What each job container may use. Default `12g` and 6 |
| `OOM_API_TOKEN` | For the API and MCP: `Authorization: Bearer <token>`. 32 characters or more, not the password; `openssl rand -hex 32` makes one. Unset: signing in with a browser is the only way in |
| `ANTHROPIC_API_KEY` | Optional. With it, an AI proposes a fix when a step fails and answers questions. **It costs money**, on your own Anthropic account, at most `OOM_AI_CAP_EUR` (default 25 euros) per job. It also sends the error, the log and what the AI looks up in the database to Anthropic. Without it a failed step shows its error and log |
| `OOM_SESSION_SECRET` | Optional, 32 characters or more. Unset, a restart signs everyone out and ends the handover links |
| `OOM_PORT` | The port on this machine. Default 8070 |
| `OOM_SOURCE_URL` | Changed the code, and do others use your server? Then the licence (AGPL-3.0, section 13) asks you to offer them your version's source: put its address here, for the link at the bottom of every screen |

[deploy.md](deploy.md) has the rest, and sign-in through an OpenID Connect
provider, which gives each person an account and jobs of their own. With one
password everyone sees the same jobs, and at most 3 can be open at a time.

## HTTPS

Point a domain name at the machine, open ports 80 and 443, and add to `.env`:

```bash
OOM_BASE_URL=https://migrate.example.com
OOM_TRUSTED_PROXIES=172.16.0.0/12
```

```bash
docker compose --profile https up -d --build
```

Caddy gets the certificate and renews it. The second line is the range Docker
gives its networks: with it the server sees each visitor's own address, and
wrong passwords count per visitor (5 in 15 minutes, 100 for everyone
together). Without a tunnel or HTTPS the tool does not go beyond the machine:
an `http://` address that is not the machine itself is refused (`not_https`).

## Where the data is

| What | Where |
|---|---|
| Backups, logs, results | `/var/lib/oom/jobs` |
| The job's databases and filestores | Docker volumes `oom-<job>-pg` and `oom-<job>-data` |
| OpenUpgrade | `/var/lib/oom/cache` |

A job goes, with everything of it, **7 days after it was last touched**.
Download your result before that. "Remove" on the start page does it at once.

## Upgrade

```bash
git pull
docker compose up -d --build
```

Do it between runs: a run that is busy stops (`worker_restarted`). Jobs stay.

## Remove it

Remove the jobs on the start page first, then:

```bash
docker compose --profile https down -v
sudo rm -r /var/lib/oom
```
