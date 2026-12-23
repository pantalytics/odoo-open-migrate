"""The end of a run: the finished database as two zips, a test copy and one to go live with.

Both come from the same `work`, so the person chooses at the end without another run:

- **live**: as it was at the customer. The scheduled actions and mail servers that were
  switched off at the restore are on again (`reactivate`), and Odoo's mark of a test copy is
  there only when the backup had it. `starts` counts what will run by itself in it.
- **test**: a copy of that database (`test`) on which Odoo's own `neutralize` ran: the
  `data/neutralize.sql` of every installed module, the open apps' and the customer's included
  (they are on the addons path). Then `testcopy.sql` for what those leave, and a look that
  nothing is on (`STILL_ON`); a copy that is not quiet is `test_copy_failed`, never handed out.

A result zip is `manifest.json` and the filestore first and `dump.sql` last, so the second one
is a copy of the first's front with its own dump behind it. The order means nothing to Odoo,
which reads a member by its name.

`pack` writes one zip of `work` as it stands, for the scripts and tests that make a backup.
"""

import errno
import json
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from . import RunError, fixes, streams
from .dockerbase import CORE_ADDONS, FILESTORE, OWNER

DUMP_TIMEOUT = 8 * 3600  # pg_dump into the zip, the filestore out
ACTIVE_BEFORE = "active_before.json"  # in the job folder: what was on in the backup
TEST = "test"  # the database that becomes the test copy
TEST_SQL = (Path(__file__).parent / "testcopy.sql").read_text()
NOT_QUIET = "The test copy could still send or charge, so it was not made: {}."
REFUSED = "Odoo could not switch everything off for the test copy, see neutralize.log."
FLAG = "(SELECT value FROM ir_config_parameter WHERE key = 'database.is_neutralized')"

# What starts by itself, per kind: its table and which rows are on.
ON = {
    "mail_servers": ("ir_mail_server", "active"),
    "incoming_mail": ("fetchmail_server", "active"),
    "scheduled_actions": ("ir_cron", "active"),
    "payment_providers": ("payment_provider", "state = 'enabled'"),
    "webhooks": ("ir_act_server", "state = 'webhook'"),
    "waiting_emails": ("mail_mail", "state = 'outgoing'"),
}
# What may not be on in a test copy. Left out is what Odoo leaves on: its dummy mail server,
# which leads nowhere, and the action that cleans up temporary records.
STILL_ON = {
    "incoming_mail": ON["incoming_mail"],
    "mail_servers": ("ir_mail_server", "active AND smtp_host <> 'invalid'"),
    "scheduled_actions": (
        "ir_cron",
        "active AND id NOT IN (SELECT res_id FROM ir_model_data WHERE model = 'ir.cron' "
        "AND module = 'base' AND name = 'autovacuum_job')",
    ),
    "payment_providers": ("payment_provider", "state <> 'disabled'"),
    "webhooks": ("ir_act_server", "state = 'webhook' AND webhook_url LIKE '%://%'"),
}


class Packing:
    """Mixed into `DockerRunner`."""

    def copies(
        self, job_dir: Path, live_zip: Path, test_zip: Path, version: str, addons: list[Path]
    ) -> dict:
        """Write both zips from `work`: `{"starts": {kind: n}, "was_test_copy": bool}`.

        `addons`: the code of the apps that are not Odoo's, for their neutralize.sql. The
        snapshots go first: every hop passed, and the second database wants the room."""
        job_dir = Path(job_dir)
        self._on_version(job_dir, version)
        for db in sorted(d for d in self.databases(job_dir) if d.startswith("snap_")):
            self._drop(job_dir, db)
        self.reactivate(job_dir)
        was = self._same_flag(job_dir)
        starts = self._on(job_dir, "work", ON)
        try:
            self.copy_db(job_dir, "work", TEST, reason="pack_failed")
            self._neutralize(job_dir, version, addons)
            self._zip(job_dir, live_zip, version, "work", copy_to=test_zip)
            self._zip(job_dir, test_zip, version, TEST, front=False)
        finally:  # also when it broke off: on a full disk a retry needs the room
            self._drop(job_dir, TEST)
        return {"starts": starts, "was_test_copy": was}

    def pack(self, job_dir: Path, out_zip: Path, version: str) -> None:
        self._on_version(job_dir, version)
        self._zip(Path(job_dir), Path(out_zip), version, "work")

    # -- what is on --------------------------------------------------------------

    def reactivate(self, job_dir: Path) -> dict[str, int]:
        """Switch back on in `work` what was on in the backup; how many rows per table."""
        path = Path(job_dir) / ACTIVE_BEFORE
        if not path.exists():  # a job restored before the switch-off: nothing was switched off
            return {}
        active = json.loads(path.read_text())
        tables = self._tables(job_dir, "work")
        sql = fixes.reactivate_sql(active, tables)
        if sql:
            self.owner_psql(job_dir, "work", sql, reason="pack_failed")
        return {t: len(active.get(t, [])) for t in fixes.SCHEDULES if t in tables}

    def _tables(self, job_dir: Path, db: str) -> list[str]:
        return self._there(job_dir, db, fixes.SCHEDULES, "restore_failed")

    def _there(self, job_dir: Path, db: str, tables, reason: str) -> list[str]:
        names = ", ".join(f"'{t}'" for t in tables)
        sql = f"SELECT relname FROM pg_class WHERE relname IN ({names}) AND relkind = 'r'"
        return self.owner_psql(job_dir, db, sql, reason=reason).split()

    def _schedules_off(self, job_dir: Path) -> None:
        """Crons and mail servers off in `ref`; the rows that were on kept in the job folder."""
        tables = self._tables(job_dir, "ref")
        active = self.owner_psql(job_dir, "ref", fixes.active_sql(tables), reason="restore_failed")
        (Path(job_dir) / ACTIVE_BEFORE).write_text(active.strip() or "{}")
        self.owner_psql(job_dir, "ref", fixes.SCHEDULES_OFF_SQL, reason="restore_failed")

    def _same_flag(self, job_dir: Path) -> bool:
        """Odoo's mark of a test copy in `work` as the backup had it; whether it had one."""
        sql = f"SELECT coalesce({FLAG}, '')"
        was = self.owner_psql(job_dir, "ref", sql, reason="pack_failed").strip()
        marked = was.lower() in ("true", "1", "t")
        if not marked:
            sql = "DELETE FROM ir_config_parameter WHERE key = 'database.is_neutralized'"
            self.owner_psql(job_dir, "work", sql, reason="pack_failed")
        return marked

    def _on(self, job_dir: Path, db: str, kinds: dict) -> dict[str, int]:
        there = self._there(job_dir, db, {t for t, _ in kinds.values()}, "pack_failed")
        parts = [
            f"'{kind}', (SELECT count(*) FROM {table} WHERE {where})"
            for kind, (table, where) in kinds.items()
            if table in there
        ]
        sql = f"SELECT json_build_object({', '.join(parts)})"
        return json.loads(self.owner_psql(job_dir, db, sql, reason="pack_failed").strip() or "{}")

    def _neutralize(self, job_dir: Path, version: str, addons: list[Path]) -> None:
        paths = [CORE_ADDONS, *(f"/mnt/addons/{i}" for i in range(len(addons)))]
        args = ["neutralize", *self.db_args(job_dir, TEST), f"--addons-path={','.join(paths)}"]
        folder = job_dir / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        image = self.image(f"odoo:{version}")
        with (folder / "neutralize.log").open("w") as fh:
            if self.odoo(job_dir, image, args, fh, addons=tuple(addons), db=TEST) != 0:
                raise RunError("test_copy_failed", REFUSED)
        self.owner_psql(job_dir, TEST, TEST_SQL, reason="test_copy_failed")
        on = {k: n for k, n in self._on(job_dir, TEST, STILL_ON).items() if n}
        flag = self.owner_psql(job_dir, TEST, f"SELECT {FLAG}", reason="test_copy_failed").strip()
        if on or flag.lower() != "true":
            said = [f"{n} {kind.replace('_', ' ')} on" for kind, n in on.items()]
            raise RunError("test_copy_failed", NOT_QUIET.format(", ".join(said) or "no mark"))

    # -- the zip -----------------------------------------------------------------

    def _on_version(self, job_dir: Path, version: str) -> None:
        sql = "SELECT latest_version FROM ir_module_module WHERE name = 'base'"
        base = self.owner_psql(job_dir, "work", sql, reason="pack_failed").strip()
        if not base.startswith(f"{version}."):
            raise RunError("pack_failed", f"work is on {base or 'no version'}, not {version}")

    def _drop(self, job_dir: Path, db: str) -> None:
        sql = f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'
        self.psql(job_dir, "postgres", sql, reason="pack_failed", single=False)
        self.sh(job_dir, f"rm -rf {FILESTORE}/{db}", reason="pack_failed")

    def _zip(
        self,
        job_dir: Path,
        out_zip: Path,
        version: str,
        db: str,
        *,
        front: bool = True,
        copy_to: Path | None = None,
    ) -> None:
        """The backup zip of `db`. `front=False`: its first part is there (`copy_to` of an
        earlier call put it there) and only the dump goes behind it."""
        tmp = out_zip.with_name(out_zip.name + ".tmp")
        folder = job_dir / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with (folder / "pack.log").open("w" if front else "a") as fh:
                started = time.monotonic()
                if front:
                    manifest = self.manifest(job_dir, version)
                    with _open(tmp, "w") as zf:
                        self._files_into(job_dir, zf, fh)
                        zf.writestr("manifest.json", json.dumps(manifest, indent=4))
                    if copy_to is not None:
                        shutil.copyfile(tmp, copy_to.with_name(copy_to.name + ".tmp"))
                left = max(60.0, DUMP_TIMEOUT - (time.monotonic() - started))
                container = self.names(job_dir)["db"]
                dump = ["docker", "exec", "--user", "postgres", container]
                dump += ["pg_dump", "-U", OWNER, "--no-owner", db]
                with _open(tmp, "a") as zf:
                    if streams.dump_into(dump, zf, "dump.sql", fh, left) != 0:
                        raise RunError("pack_failed", "pg_dump failed, see pack.log")
        except BaseException as exc:
            tmp.unlink(missing_ok=True)
            if copy_to is not None:
                copy_to.with_name(copy_to.name + ".tmp").unlink(missing_ok=True)
            if getattr(exc, "errno", None) == errno.ENOSPC:  # the end of the zip
                raise RunError(*streams.NO_DISK) from None
            raise
        tmp.replace(out_zip)

    def _files_into(self, job_dir: Path, zf: zipfile.ZipFile, fh) -> None:
        cp = streams.popen(
            ["docker", "cp", f"{self.names(job_dir)['db']}:{FILESTORE}/work", "-"],
            stdout=subprocess.PIPE,
            stderr=fh,
        )
        with streams.bounded(cp, DUMP_TIMEOUT, "pack_failed", "the filestore"):
            streams.untar_filestore(cp.stdout, zf)
            rc = streams.wait(cp, DUMP_TIMEOUT)
        if rc != 0:
            raise RunError("pack_failed", "the filestore could not be copied out, see pack.log")

    def manifest(self, job_dir: Path, version: str) -> dict:
        """manifest.json as Odoo's `dump_db_manifest` (odoo/service/db.py) writes it, for `work`."""
        script = (
            "import json, odoo.release as r; print(json.dumps({'version': r.version, "
            "'version_info': list(r.version_info), 'major_version': r.major_version}))"
        )
        image = self.image(f"odoo:{version}")
        out = self.docker(
            *("run", "--rm", "--network", "none", *self.isolated()),
            *("--entrypoint", "python3", image, "-c", script),
            reason="pack_failed",
        )
        release = json.loads(out.stdout.strip().splitlines()[-1])
        server = int(
            self.owner_psql(job_dir, "work", "SHOW server_version_num", reason="pack_failed")
        )
        modules = self.owner_psql(
            job_dir,
            "work",
            "SELECT coalesce(json_object_agg(name, latest_version), '{}') "
            "FROM ir_module_module WHERE state = 'installed'",
            reason="pack_failed",
        )
        major, minor = divmod(server / 100, 100)  # Odoo's own sum: 160009 gives "16.0"
        return {
            "odoo_dump": "1",
            "db_name": "work",
            "version": release["version"],
            "version_info": release["version_info"],
            "major_version": release["major_version"],
            "pg_version": f"{int(major)}.{int(minor)}",
            "modules": json.loads(modules),
        }


def _open(path: Path, mode: str) -> zipfile.ZipFile:
    return zipfile.ZipFile(path, mode, zipfile.ZIP_DEFLATED, allowZip64=True)
