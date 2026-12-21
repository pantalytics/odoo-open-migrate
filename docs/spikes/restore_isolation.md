# Spike: a customer's backup cannot reach past its own database (2026-12-21)

**Question.** The backup zip is the customer's. Its `dump.sql` goes into
`psql`, and Odoo runs on what it restores. What can a crafted backup do on
the worker, and what stops it?

**Measured on.** Docker 29.9.3 on Linux 6.18, `mirror.gcr.io/library/postgres:16`
= `postgres:16.16` (`sha256:ecbbbb045309...`, psql and pg_dump 16.16),
`odoo:18.0` and `odoo:19.0` (`19.0-20261215`), gVisor `runsc`
release 20261214.0 (`gvisor.tar.bz2`, sha512 `d35b7709...9298181`). Demo
data only.

## What a dump could do before

`psql` reads meta-commands as well as SQL. Piped into
`docker exec -i <db> psql -U odoo` (root in the container, `odoo` the
image's superuser):

| dump.sql holds | came out |
|---|---|
| `\! id` on its own line | `uid=0(root)` in the database container |
| `SELECT 1; \! echo X` (mid-line) | `X`: psql reads a meta-command anywhere outside quotes |
| `-- x \! echo X`, `/* \! */`, `'...\! ...'`, `$x$...\! ...$x$` | nothing: not inside comments or quotes |
| `COPY (SELECT 1) TO PROGRAM 'id'` | ran, as the postgres user (superuser) |

## What stops it now, in layers

1. **The filter** (`runner/dumpguard.py`): outside COPY data a line whose
   first non-blank character is `\` is `dump_meta_command`; a COPY that is
   not pg_dump's `COPY <table> (<cols>) FROM stdin;` on its own line is
   `dump_bad_copy`. It follows statements as psql's lexer does
   (`runner/sqlscan.py`: block and line comments, quotes, E-strings, dollar
   quotes), so a COPY header inside an open comment or string does not open
   data mode. It reads strings with `standard_conforming_strings` on and
   refuses any mention of the setting but pg_dump's `SET ... = on;`; dynamic
   SQL that switches it is left to layer 2. A genuine dump passes unchanged:
   an Odoo 19.0 `base` database dumped with `pg_dump --no-owner` (Odoo's
   `dump_db`), 3.5 MB, 134 COPY blocks, came out byte for byte except its two
   `\restrict` lines.
2. **psql's restricted mode.** The stream starts with `\restrict <random
   key>`. Measured: after it, `\! echo X` (own line or mid-line) gives
   `backslash commands are restricted; only \unrestrict is allowed`, exit 3,
   nothing ran; COPY data (including rows starting `\\`) and `\.` load as
   before. A second `\restrict` is refused the same way, which is why the
   dump's own `\restrict <key>` and `\unrestrict <key>` are taken out.
   pg_dump writes exactly those two meta-commands: `\restrict` before the
   first statement and `\unrestrict` with the same key as the last line
   (16.10+, 17.6+); without `-C` no `\connect`. The filter allows `\restrict`
   only as the first meta-command and `\unrestrict` only with its key and
   nothing but blank lines after it. psql needs 16.10 or later for this, so
   the image is pinned to `postgres:16.16`.
3. **No superuser.** The image's superuser is `oom_admin`, reached only over
   the socket with `docker exec --user postgres` (trust on the local
   socket; `psql -U odoo` connects the same way). The restore, Odoo,
   OpenUpgrade, the fixes and `pg_dump` run as `odoo`, `NOSUPERUSER
   NOCREATEDB NOCREATEROLE`, the owner of `ref`, `work` and the snapshots.
   As that owner, measured:

   | asked | answer |
   |---|---|
   | `DO $$ EXECUTE 'COPY ... TO PROGRAM ...' $$` | permission denied to COPY to or from an external program |
   | `lo_export(...)` | permission denied for function lo_export |
   | `ALTER SYSTEM SET ...` | permission denied to set parameter |
   | `CREATE EXTENSION plpython3u`, `LANGUAGE C` | not available, permission denied for language c |
   | `CREATE EXTENSION pg_trgm` / `unaccent` + `COMMENT ON EXTENSION` | ok: trusted extensions, owned by the database owner |

   Trusted extensions are not created beforehand as the superuser: then
   the dump's `COMMENT ON EXTENSION` fails (must be owner). The trusted ones in
   postgres:16 are btree_gin, btree_gist, citext, cube, dict_int,
   fuzzystrmatch, hstore, intarray, isn, lo, ltree, pg_trgm, pgcrypto,
   plpgsql, seg, tablefunc, tcn, tsm_system_rows, tsm_system_time, unaccent,
   uuid-ossp. `pg_stat_statements` and `pg_buffercache` (statistics, common
   on managed hosts, not trusted) are made by the superuser in the still
   empty `ref`, before the restore, when the dump's head asks for them in
   pg_dump's form; the dump's own lines for them and for `plpgsql` (older
   pg_dump writes its CREATE and COMMENT) are taken out. Any other extension
   is `extension_not_allowed` (postgres_fdw and dblink reach the network,
   adminpack files).

   **The superuser never reads a job database.** A dump can make
   `ir_module_module` or `ir_cron` a view over a plpgsql function, and a
   function runs with its caller's rights: a superuser's count of installed
   modules would have run `ALTER ROLE odoo SUPERUSER` and `COPY ... TO
   PROGRAM`. Every query on ref, work or a snapshot runs as the owner (or
   the read-only reader); `oom_admin` touches the `postgres` database only
   (databases, roles), plus the two extensions above in an empty database.
   `tests/integration/test_restore_isolation.py` restores exactly that view
   and function: no marker, `odoo` stays NOSUPERUSER.
   openupgradelib at the pinned commit has no database-superuser call
   (`grep` for `session_replication_role`, `ALTER SYSTEM`, `CREATE
   EXTENSION`, `pg_authid`, `DISABLE TRIGGER ALL`: none). The real hop
   18.0 to 19.0 (`tests/integration/test_docker_hop.py`: demo database
   made, packed, restored, upgraded, packed and restored again, all as the
   owner) passed with no `permission denied` in its log.

## The containers

`--cap-drop ALL` and back only what starts, tried one set at a time:

| image | capabilities | without one |
|---|---|---|
| postgres:16.16 | CHOWN SETUID SETGID FOWNER DAC_OVERRIDE | no FOWNER: chmod of the data folder refused (warns, starts); no DAC_OVERRIDE: entrypoint cannot read its data folder, exits |
| odoo:18.0, odoo:19.0 (as odoo) | none | |
| the chown helper (odoo image, root) | CHOWN DAC_OVERRIDE FOWNER | |

Plus `--security-opt no-new-privileges`, `--pids-limit 4096`, memory and
CPUs as before, the `--internal` network, Odoo with `--workers=0
--max-cron-threads=0`, and each Odoo run's log capped (first 256 MiB, last
4 MiB). `CapBnd` of the database container's PID 1 read back as exactly
those five.

## gVisor (`OOM_JOB_RUNTIME=runsc`)

Installed from `gvisor.tar.bz2` (`runsc`, `containerd-shim-runsc-v1`,
`gvisor-bin/` next to them), registered in `/etc/docker/daemon.json`,
`kill -HUP` of dockerd. `uname -r` in a container: `4.19.0-gvisor`.

- postgres:16.16 starts with the five capabilities, the restore tests
  (`tests/integration/test_restore_isolation.py`, `test_readonly_pg.py`)
  pass under runsc as under runc: 8 passed in 44 s against 24 s.
- **Incompatibility:** Docker's DNS on a user-defined network does not
  answer inside gVisor (its own network stack): `getent hosts <db>` gives
  nothing, the address answers. The Odoo container therefore gets
  `--add-host <db>:<address>` when a runtime is set
  (`DockerBase.db_host_entry`). Without it the 18.0 demo database failed:
  `could not translate host name ... Temporary failure in name resolution`.
- After the review fixes (superuser off the job databases, extensions,
  the lexer): 13 Docker-marked tests passed under runc in 300 s and under
  runsc in 551 s.
- Before them: every Docker-marked test passed under runsc: 10 passed in 504 s (the
  18.0 to 19.0 hop 108 s, against 58 s under runc; the demo database 109 s
  against 53 s). Under runc: the same 10 passed.

## What ran

```bash
OOM_DOCKER=1 pytest -m docker -q tests/integration/                    # runc
OOM_DOCKER=1 OOM_JOB_RUNTIME=runsc pytest -m docker -q tests/integration/
```

## Limits, for the owner

- Dynamic SQL in a function or `DO` block is not read by the filter; the
  owner's privileges are what stop it, and an owner can still fill its own
  database or spin the CPU within the container's limits.
- A container left at `needs_fix` keeps running until the job is removed or
  given up.
