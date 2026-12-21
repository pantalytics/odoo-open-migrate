"""The runner on the worker: Odoo's official images and OpenUpgrade, in Docker.

Databases `ref`, `work` and `snap_<n>` live in the job's PostgreSQL, each
with its filestore in `/var/lib/odoo/filestore/<db>` (the names and
containers are in dockerbase.py). A snapshot is `CREATE DATABASE ...
TEMPLATE` plus `cp -a` of the filestore.

A hop, every step written to `<job_dir>/logs/<from>-<to>.log`:

1. neutralize, when asked (fixes.py says what that does);
2. the approved pre fixes, in the order given (fixes.py says how each kind runs);
3. OpenUpgrade: the spike's command line (docs/spikes/l10n_nl.md) on the
   target series' image, with OpenUpgrade at the commit pinned in
   `data/<from>-<to>.json`, openupgradelib at a pinned commit, and the
   `addons` folders after Odoo's own on the addons path;
4. the approved post fixes, in the order given;
5. neutralize again, when asked: the update can switch a cron back on.

The first step that fails ends the hop: `ok=False` and the log around its
first error. Images, checkouts and the database server are not steps: when
they fail the runner raises `RunError`, since no fix in the recipe can help.

`query` runs as `oom_reader` (member of `pg_read_all_data`, no superuser) in
a READ ONLY transaction, after readonly.py let the text through.
"""

import json
import subprocess
import time
import zipfile
from pathlib import Path

from .. import backup
from ..recipe import Fix
from . import HopResult, RunError, fixes, logtail, readonly, streams
from .dockerbase import CORE_ADDONS, FILESTORE, READER, DockerBase

QUERY_TIMEOUT_MS = 60_000


class DockerRunner(DockerBase):
    def restore(self, job_dir: Path, backup_zip: Path) -> None:
        job_dir = Path(job_dir)
        try:
            backup.read(backup_zip)
        except backup.Refused as exc:
            raise RunError("restore_failed", f"{exc.reason}: {exc.detail}") from None
        self.cleanup(job_dir)
        self.start(job_dir)
        db = self.names(job_dir)["db"]
        self.psql(job_dir, "postgres", "CREATE DATABASE ref", reason="restore_failed", single=False)
        self.sh(job_dir, f"mkdir -p {FILESTORE}/ref", reason="restore_failed")
        log = _log(job_dir, "restore.log")
        with zipfile.ZipFile(backup_zip) as zf, log.open("w") as fh:
            psql = ["docker", "exec", "-i", db, "psql", "-X", "-q", "-o", "/dev/null"]
            psql += ["-v", "ON_ERROR_STOP=1"]
            with zf.open("dump.sql") as dump:
                streams.pipe_in([*psql, "-U", "odoo", "-d", "ref"], dump, fh, log, "restore_failed")
            cp = streams.popen(
                ["docker", "cp", "-", f"{db}:{FILESTORE}/ref"], stdin=subprocess.PIPE, stdout=fh
            )
            try:
                streams.tar_filestore(zf, cp.stdin)
            finally:
                cp.stdin.close()
            if cp.wait() != 0:
                raise RunError("restore_failed", "the filestore could not be copied in")
        installed = self.psql(
            job_dir,
            "ref",
            "SELECT count(*) FROM ir_module_module WHERE state = 'installed'",
            reason="restore_failed",
        )
        if int(installed.strip() or 0) == 0:
            raise RunError("restore_failed", "the restored database has no installed module")
        self.copy_db(job_dir, "ref", "work", reason="restore_failed")

    def snapshot(self, job_dir: Path, n: int) -> None:
        self.copy_db(job_dir, "work", f"snap_{int(n)}", reason="snapshot_failed")

    def rollback(self, job_dir: Path, n: int) -> None:
        snap = f"snap_{int(n)}"
        if snap not in self.databases(job_dir):
            raise RunError("snapshot_failed", f"there is no snapshot {int(n)}")
        self.copy_db(job_dir, snap, "work", reason="snapshot_failed")

    def hop(
        self,
        job_dir: Path,
        hop: tuple[str, str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
        neutralize: bool,
    ) -> HopResult:
        job_dir = Path(job_dir)
        source, target = hop
        ou, oulib = self.openupgrade(source, target), self.openupgradelib()
        new = self.image(f"odoo:{target}")
        old = self.image(f"odoo:{source}") if any(f.kind == "uninstall" for f in fixes_pre) else ""
        self.start(job_dir)
        log = _log(job_dir, f"{source}-{target}.log")
        started = time.monotonic()
        steps = []
        if neutralize:
            steps.append(("neutralize", lambda fh: self._sql(job_dir, fixes.NEUTRALIZE_SQL, fh)))
        for fix in fixes_pre:
            steps.append((f"pre fix {fix.id} ({fix.kind})", self._fix(job_dir, fix, old, [])))
        steps.append(
            (
                "openupgrade",
                lambda fh: self._upgrade(job_dir, new, ou, oulib, addons, neutralize, fh),
            )
        )
        for fix in fixes_post:
            steps.append((f"post fix {fix.id} ({fix.kind})", self._fix(job_dir, fix, new, addons)))
        if neutralize:
            steps.append(
                ("neutralize again", lambda fh: self._sql(job_dir, fixes.NEUTRALIZE_SQL, fh))
            )
        with log.open("w") as fh:
            for name, step in steps:
                fh.write(f"=== oom: {name}\n")
                fh.flush()
                offset = fh.tell()
                if not step(fh):
                    fh.write(f"=== oom: {name} failed\n")
                    fh.flush()
                    text = log.read_bytes()[offset:].decode(errors="replace")
                    return HopResult(
                        False, time.monotonic() - started, log, logtail.error_tail(text)
                    )
            fh.write("=== oom: hop done\n")
        return HopResult(True, time.monotonic() - started, log)

    def query(self, job_dir: Path, db: str, sql: str, limit: int = 50) -> list[dict]:
        statement = readonly.check(sql)
        if db not in ("ref", "work"):
            raise RunError("no_such_db", "only ref and work can be queried")
        wrapped = (
            "SELECT coalesce(json_agg(oom_r), '[]'::json) FROM "
            f"(SELECT * FROM ({statement}\n) AS oom_q LIMIT {max(0, int(limit))}) AS oom_r"
        )
        opts = f"-c default_transaction_read_only=on -c statement_timeout={QUERY_TIMEOUT_MS}"
        proc = self.exec(
            job_dir,
            *("psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", READER, "-d", db),
            input=wrapped,
            env={"PGOPTIONS": opts},
            check=False,
        )
        if proc.returncode != 0:
            message = logtail.redact(streams.last_line(proc.stderr or proc.stdout or ""))
            if "read-only transaction" in message:
                raise RunError("not_read_only", message)
            raise RunError("query_failed", message)
        return json.loads(proc.stdout)

    def pack(self, job_dir: Path, out_zip: Path, version: str) -> None:
        job_dir, out_zip = Path(job_dir), Path(out_zip)
        db = self.names(job_dir)["db"]
        base = self.psql(
            job_dir,
            "work",
            "SELECT latest_version FROM ir_module_module WHERE name = 'base'",
            reason="pack_failed",
        ).strip()
        if not base.startswith(f"{version}."):
            raise RunError("pack_failed", f"work is on {base or 'no version'}, not {version}")
        manifest = self.manifest(job_dir, version)
        tmp = out_zip.with_name(out_zip.name + ".tmp")
        log = _log(job_dir, "pack.log")
        try:
            with (
                zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as zf,
                log.open("w") as fh,
            ):
                dump = ["docker", "exec", db, "pg_dump", "-U", "odoo", "--no-owner", "work"]
                if streams.dump_into(dump, zf, "dump.sql", fh) != 0:
                    raise RunError("pack_failed", "pg_dump failed, see pack.log")
                cp = streams.popen(
                    ["docker", "cp", f"{db}:{FILESTORE}/work", "-"],
                    stdout=subprocess.PIPE,
                    stderr=fh,
                )
                streams.untar_filestore(cp.stdout, zf)
                if cp.wait() != 0:
                    raise RunError(
                        "pack_failed", "the filestore could not be copied out, see pack.log"
                    )
                zf.writestr("manifest.json", json.dumps(manifest, indent=4))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        tmp.replace(out_zip)

    def cleanup(self, job_dir: Path) -> None:
        n = self.names(job_dir)
        self.check_docker()
        label = ["--filter", f"label={n['label']}"]
        containers = self.docker("ps", "-aq", *label, check=False).stdout.split()
        for name in dict.fromkeys([*containers, n["odoo"], n["db"]]):
            self.docker("rm", "-f", "-v", name, check=False)
        volumes = self.docker("volume", "ls", "-q", *label, check=False).stdout.split()
        for vol in dict.fromkeys([*volumes, n["pg"], n["data"]]):
            self.docker("volume", "rm", "-f", vol, check=False)
        self.docker("network", "rm", n["net"], check=False)

    # -- beyond the protocol --------------------------------------------------

    def manifest(self, job_dir: Path, version: str) -> dict:
        """manifest.json as Odoo's `dump_db_manifest` (odoo/service/db.py) writes it, for `work`."""
        script = (
            "import json, odoo.release as r; print(json.dumps({'version': r.version, "
            "'version_info': list(r.version_info), 'major_version': r.major_version}))"
        )
        image = self.image(f"odoo:{version}")
        out = self.docker(
            "run", "--rm", "--entrypoint", "python3", image, "-c", script, reason="pack_failed"
        )
        release = json.loads(out.stdout.strip().splitlines()[-1])
        server = int(self.psql(job_dir, "work", "SHOW server_version_num", reason="pack_failed"))
        modules = self.psql(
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

    def make_demo(self, job_dir: Path, series: str, modules: list[str], script: str = "") -> None:
        """A fresh `work` database with Odoo's demo data, for the test set.

        `script`, when given, runs in `odoo shell` afterwards (records of a
        customer's kind: no xml id). It must commit.
        """
        job_dir = Path(job_dir)
        self.start(job_dir)
        names = ",".join(fixes.module_name(m) for m in modules)
        base = [*self.db_args(job_dir), "--no-http", f"--addons-path={CORE_ADDONS}"]
        args = [*base, "--stop-after-init", "-i", names]
        if int(series.split(".")[0]) >= 19:
            args.append("--with-demo")  # 19.0 loads demo data only when asked
        image = self.image(f"odoo:{series}")
        with _log(job_dir, f"demo-{series}.log").open("w") as fh:
            if self.odoo(job_dir, image, args, fh) != 0:
                raise RunError("restore_failed", f"the {series} demo database was not made")
            if script and self.odoo(job_dir, image, ["shell", *base], fh, input=script) != 0:
                raise RunError("restore_failed", f"the {series} demo script failed")

    # -- the steps of a hop -------------------------------------------------------

    def _sql(self, job_dir: Path, sql: str, fh) -> bool:
        proc = self.exec(
            job_dir,
            *("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-U", "odoo", "-d", "work"),
            "--single-transaction",
            input=sql,
            check=False,
        )
        fh.write(proc.stdout or "")
        fh.write(proc.stderr or "")
        if proc.returncode != 0:
            fh.write(
                f"ERROR oom: the SQL stopped (exit {proc.returncode}), nothing of it was kept\n"
            )
        return proc.returncode == 0

    def _fix(self, job_dir: Path, fix: Fix, image: str, addons: list[Path]):
        def run(fh) -> bool:
            try:
                if fix.kind == "sql":
                    return self._sql(job_dir, fix.body, fh)
                if fix.kind == "rename":
                    return self._sql(job_dir, fixes.rename_sql(fix.body), fh)
                if fix.kind == "uninstall":
                    return self._uninstall(job_dir, fix.body, image, addons, fh)
            except fixes.BadModuleName as exc:
                fh.write(f"ERROR oom: {exc}\n")
                return False
            fh.write(f"ERROR oom: unknown fix kind {fix.kind}\n")
            return False

        return run

    def _state(self, job_dir: Path, module: str) -> str:
        return self.psql(
            job_dir, "work", fixes.module_state_sql(module), reason="docker_failed"
        ).strip()

    def _uninstall(self, job_dir: Path, module: str, image: str, addons: list[Path], fh) -> bool:
        module = fixes.module_name(module)
        before = self._state(job_dir, module)
        if before not in ("installed", "to upgrade"):
            fh.write(f"ERROR oom: uninstall {module}: it is {before}, not installed\n")
            return False
        args = ["shell", *self.db_args(job_dir), "--no-http", f"--addons-path={_paths(addons)}"]
        script = fixes.uninstall_script(module)
        rc = self.odoo(job_dir, image, args, fh, addons=tuple(addons), input=script)
        after = self._state(job_dir, module)
        fh.write(f"oom: uninstall {module}: exit {rc}, {before} to {after}\n")
        if after != "uninstalled":
            fh.write(f"ERROR oom: uninstall {module}: it is {after} afterwards\n")
            return False
        return True

    def _upgrade(self, job_dir, image, ou, oulib, addons, neutralize, fh) -> bool:
        args = [*self.db_args(job_dir), "--stop-after-init", "--no-http", "--max-cron-threads=0"]
        args += [
            f"--addons-path={_paths(addons, '/ou')}",
            "--upgrade-path=/ou/openupgrade_scripts/scripts",
            "--update=all",
            "--load=base,web,openupgrade_framework",
            "--log-level=info",
        ]
        if neutralize:
            args += fixes.NEUTRALIZE_ARGS
        mounts = ("-v", f"{ou}:/ou:ro", "-v", f"{oulib}:/oulib:ro", "-e", "PYTHONPATH=/oulib")
        rc = self.odoo(job_dir, image, args, fh, mounts=mounts, addons=tuple(addons))
        fh.write(f"oom: openupgrade exit {rc}\n")
        return rc == 0


def _paths(addons: list[Path], *more: str) -> str:
    return ",".join([CORE_ADDONS, *more, *(f"/mnt/addons/{i}" for i in range(len(addons)))])


def _log(job_dir: Path, name: str) -> Path:
    folder = Path(job_dir) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name
