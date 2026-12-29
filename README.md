# odoo-open-migrate

Moves an Odoo database to a newer Odoo version, from the backup zip Odoo itself makes.
You drop the zip; it checks what can come along, asks for the new code of apps that are not Odoo's, upgrades one version at a time with OCA OpenUpgrade, and hands back a zip for the new version with a report that compares old and new.
When a step fails, an AI proposes a fix; it runs only after you say yes.
The result is always Odoo Community 19. The backup can be Community 16 to 19 (one on 19 already is loaded, checked and packed again, its apps with the code you give), or Enterprise 16 to 19: open apps take over what they can of the Enterprise apps, and the rest of their data comes as a separate download ([docs/enterprise.md](docs/enterprise.md)).
It runs on a throwaway server per job. Licence: AGPL-3.0.
Sign-in is any OpenID Connect provider (`OOM_OIDC_*`, see [API.md](API.md)) or one shared password (`OOM_PASSWORD`); without either it serves localhost only.

**Host it yourself:** a Linux machine with Docker and about five minutes, [docs/self-host.md](docs/self-host.md).

```bash
pip install -e .
python -m odoo_open_migrate check <backup.zip>
python -m odoo_open_migrate serve --fake   # the tool's screens, with a pretend runner
```

## Uploads through a bucket (optional)

Backups are uploaded to the server as multipart by default. To send them straight from the browser to an S3 bucket instead, in parts, with the server only signing each request, set the five required `OOM_UPLOAD_S3_*` variables below. The drop zone and the signing come from [odoo-open-file-upload](https://github.com/pantalytics/odoo-open-file-upload). Once a file is in the bucket, the server copies it into the job's folder with the same size and disk checks as the multipart upload, then deletes it from the bucket.

| Variable | Needed | Secret | Example |
|---|---|---|---|
| `OOM_UPLOAD_S3_ENDPOINT` | yes | no | `https://s3.example.com` |
| `OOM_UPLOAD_S3_REGION` | yes | no | `eu-1` |
| `OOM_UPLOAD_S3_BUCKET` | yes | no | `migrate-uploads` |
| `OOM_UPLOAD_S3_ACCESS_KEY` | yes | yes | from your secret store |
| `OOM_UPLOAD_S3_SECRET_KEY` | yes | yes | from your secret store |
| `OOM_UPLOAD_S3_PATH_STYLE` | no | no | `true` (default) or `false` for `https://<bucket>.<host>/` |

With none of them set, `serve` says on start-up that uploads come in as multipart, and works as before. With only some set, it stops with `misconfigured` and names what is missing. The upload tokens are signed with a key derived from `OOM_SESSION_SECRET` (a random one per process in local mode), so there is nothing else to set. All of one person's uploads go under one key prefix, so they hold at most 10 GiB in the bucket at a time. The bucket's CORS and lifecycle rules are in [docs/deploy.md](docs/deploy.md).

## What it does with your backup

The backup is treated as untrusted. Its `dump.sql` is checked on its way into PostgreSQL (a psql command in it, or a COPY that is not pg_dump's, stops the restore with `dump_meta_command` or `dump_bad_copy`), it loads as the database's owner and never as a superuser, and every job container runs without Linux capabilities it does not need, on a network with no way out, optionally under gVisor (`OOM_JOB_RUNTIME=runsc`, see [docs/deploy.md](docs/deploy.md)). Crons and mail servers are switched off from the restore on, so nothing in the database runs or sends during the upgrade. The result comes twice, and the person chooses: a test copy, on which mail, scheduled actions, payments and webhooks are off and Odoo shows its banner, or the database to go live with, as it was in the backup. The report says what starts again in the second (`report.result`, [API.md](API.md)).

## Open source and community

Open Migrate is open source (LGPL-3). Discuss, report issues and contribute on GitHub: [repository](https://github.com/pantalytics/odoo-open-migrate), [issues](https://github.com/pantalytics/odoo-open-migrate/issues), [discussions](https://github.com/pantalytics/odoo-open-migrate/discussions), [pull requests](https://github.com/pantalytics/odoo-open-migrate/pulls), [CONTRIBUTING.md](https://github.com/pantalytics/odoo-open-migrate/blob/main/CONTRIBUTING.md). This repository is a standalone migration tool without an Odoo addon module, so the Community page lives on GitHub only.
