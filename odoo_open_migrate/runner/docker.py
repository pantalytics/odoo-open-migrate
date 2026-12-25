"""The runner on the worker: Odoo's official images and OpenUpgrade, in Docker.

Databases `ref`, `work` and `snap_<n>` live in the job's PostgreSQL, each
with its filestore in `/var/lib/odoo/filestore/<db>` (the names and
containers are in dockerbase.py). A snapshot is `CREATE DATABASE ...
TEMPLATE ... STRATEGY FILE_COPY` plus `cp -al` of the filestore (hard
links, `DockerBase.copy_db` says why that is safe). Snapshot 0, taken right
after the restore, would be a third copy of `ref`: it is skipped while
`work` is still `ref` (a marker file in the job folder says so), and
`rollback(0)` then copies `ref` back instead.

A hop, every step written to `<job_dir>/logs/<from>-<to>.log`:

The restore (dumpguard.py says why each layer): `dump.sql` through the
filter into `psql` in psql's restricted mode, as the database's owner
`odoo` (no superuser) with `docker exec --user postgres`; then crons and
mail servers off in `ref` before `work` is copied from it, with the rows
that were on kept in `active_before.json` for `reactivate`.

1. the part of our own steps that must run before OpenUpgrade (deviations/), then
   the approved pre fixes, in the order given (fixes.py says how each kind runs);
2. OpenUpgrade: the spike's command line (docs/spikes/l10n_nl.md) on the
   target series' image, with OpenUpgrade at the commit pinned in
   `data/<from>-<to>.json`, openupgradelib at a pinned commit, and the
   `addons` folders after Odoo's own on the addons path; for a target OpenUpgrade has
   no scripts for yet, ours laid over it (ownscripts.py);
3. our own standard steps for this hop (deviations/), minus those the recipe skips;
   then the approved post fixes, in the order given: the recipe has the last word.

No step marks the database a test copy: what is on stays as the restore left it, and Odoo runs
without a cron thread, a mail server or a network. The two results are made at the end
(packing.py).

The first step that fails ends the hop: `ok=False` and the log around its
first error. Images, checkouts and the database server are not steps: when
they fail the runner raises `RunError`, since no fix in the recipe can help.

`query` runs as `oom_reader` (member of `pg_read_all_data`, no superuser) in
a READ ONLY transaction, after readonly.py let the text through, with
`psql -c` as the container's `postgres` user (not root).

Every step has a deadline. A fix's SQL has `statement_timeout`
(`FIX_TIMEOUT_MS`) and the call around it a little longer; past either the
hop fails with an `ERROR oom:` line in its log, like any failed step.
"""

import json
import secrets
import subprocess
import time
import zipfile
from pathlib import Path

from .. import backup, deviations, hops
from ..recipe import Fix
from . import (
    HopResult,
    RunError,
    dumpguard,
    fixes,
    isolation,
    logtail,
    ownscripts,
    readonly,
    streams,
)
from .community import CommunitySteps
from .dockerbase import CORE_ADDONS, FILESTORE, OWNER, READER, DockerBase, DockerTimeout
from .packing import ACTIVE_BEFORE, DUMP_TIMEOUT, Packing  # noqa: F401
from .screens import FORGET_KEEP, KEEP_AT, KEEP_MOUNT, ScreenSteps

QUERY_TIMEOUT_MS = 60_000  # the agent's and the MCP's queries
FIX_TIMEOUT_MS = 2 * 3600 * 1000  # one SQL fix, or neutralizing
RESTORE_TIMEOUT = 8 * 3600  # dump.sql into psql, the filestore in
WORK_IS_REF = ".oom-work-is-ref"  # in the job folder: `work` is a plain copy of `ref`


class DockerRunner(CommunitySteps, ScreenSteps, Packing, DockerBase):
    def restore(self, job_dir: Path, backup_zip: Path) -> None:
        job_dir = Path(job_dir)
        try:
            backup.read(backup_zip)
        except backup.Refused as exc:
            raise RunError("restore_failed", f"{exc.reason}: {exc.detail}") from None
        self.cleanup(job_dir)
        self.start(job_dir)
        db = self.names(job_dir)["db"]
        create = f"CREATE DATABASE ref OWNER {OWNER}"
        self.psql(job_dir, "postgres", create, reason="restore_failed", single=False)
        self.sh(job_dir, f"mkdir -p {FILESTORE}/ref", reason="restore_failed")
        log = _log(job_dir, "restore.log")
        started = time.monotonic()
        with zipfile.ZipFile(backup_zip) as zf, log.open("w") as fh:
            psql = ["docker", "exec", "-i", "--user", "postgres", db, "psql", "-X", "-q"]
            psql += ["-o", "/dev/null", "-v", "ON_ERROR_STOP=1", "-U", OWNER, "-d", "ref"]
            try:
                with zf.open("dump.sql") as head:
                    made = dumpguard.wanted(head)
                for name in sorted(made):
                    self.admin_extension(job_dir, "ref", name)
                with zf.open("dump.sql") as dump:
                    guarded = dumpguard.GuardedDump(dump, secrets.token_hex(16), made)
                    streams.pipe_in(psql, guarded, fh, log, "restore_failed", RESTORE_TIMEOUT)
            except streams.STREAM_ERRORS as exc:
                raise RunError(
                    "restore_failed", f"dump.sql broke off ({type(exc).__name__})"
                ) from None
            cp = streams.popen(
                ["docker", "cp", "-", f"{db}:{FILESTORE}/ref"], stdin=subprocess.PIPE, stdout=fh
            )
            left = max(60.0, RESTORE_TIMEOUT - (time.monotonic() - started))
            with streams.bounded(cp, left, "restore_failed", "the filestore"):
                try:
                    streams.tar_filestore(zf, cp.stdin)
                finally:
                    cp.stdin.close()
                rc = streams.wait(cp, left)
            if rc != 0:
                raise RunError("restore_failed", "the filestore could not be copied in")
        installed = self.owner_psql(
            job_dir,
            "ref",
            "SELECT count(*) FROM ir_module_module WHERE state = 'installed'",
            reason="restore_failed",
        )
        if int(installed.strip() or 0) == 0:
            raise RunError("restore_failed", "the restored database has no installed module")
        self._schedules_off(job_dir)
        self.copy_db(job_dir, "ref", "work", reason="restore_failed")
        _work_is_ref(job_dir, True)

    def snapshot(self, job_dir: Path, n: int) -> None:
        if int(n) == 0 and _work_is_ref(job_dir):
            return  # rollback(0) copies ref
        self.copy_db(job_dir, "work", f"snap_{int(n)}", reason="snapshot_failed")

    def rollback(self, job_dir: Path, n: int) -> None:
        snap = f"snap_{int(n)}"
        databases = self.databases(job_dir)
        if snap in databases:
            self.copy_db(job_dir, snap, "work", reason="snapshot_failed")
            _work_is_ref(job_dir, False)
        elif int(n) == 0 and "ref" in databases:
            self.copy_db(job_dir, "ref", "work", reason="snapshot_failed")
            _work_is_ref(job_dir, True)
        else:
            raise RunError("snapshot_failed", f"there is no snapshot {int(n)}")

    def hop(
        self,
        job_dir: Path,
        hop: tuple[str, str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
    ) -> HopResult:
        job_dir = Path(job_dir)
        source, target = hop
        if int(target.split(".")[0]) > hops.newest(self.trial):
            raise RunError("target_unsupported", f"{hops.label(hop)} is not switched on")
        ou, oulib = self.openupgrade(source, target), self.openupgradelib()
        scripts = ownscripts.place(job_dir, target, ou)
        new = self.image(f"odoo:{target}")
        old = self.image(f"odoo:{source}") if any(f.kind == "uninstall" for f in fixes_pre) else ""
        self.start(job_dir)
        _work_is_ref(job_dir, False)
        log = _log(job_dir, f"{source}-{target}.log")
        steps = []
        skipped = {f.body.strip() for f in [*fixes_pre, *fixes_post] if f.kind == "skip"}
        ours = [d for d in deviations.for_hop(f"{source} to {target}") if d.name not in skipped]
        for own in ours:
            if sql := own.pre_sql():
                steps.append((f"own step {own.name}, before", self._own(job_dir, sql)))
        for fix in fixes_pre:
            steps.append((f"pre fix {fix.id} ({fix.kind})", self._fix(job_dir, fix, old, [])))
        steps.append(
            (
                "openupgrade",
                lambda fh: self._upgrade(job_dir, new, ou, oulib, scripts, addons, fh),
            )
        )
        for own in ours:
            if sql := own.sql():
                steps.append((f"own step {own.name}", self._own(job_dir, sql)))
        for fix in fixes_post:
            steps.append((f"post fix {fix.id} ({fix.kind})", self._fix(job_dir, fix, new, addons)))
        return self.run_steps(job_dir, log, steps)

    def changed(self, job_dir: Path) -> None:
        """`work` is about to differ from the backup."""
        _work_is_ref(job_dir, False)

    def query(
        self,
        job_dir: Path,
        db: str,
        sql: str,
        limit: int = 50,
        timeout_ms: int = QUERY_TIMEOUT_MS,
        max_bytes: int = isolation.QUERY_BYTES,
    ) -> list[dict]:
        """The rows of one read-only statement; an answer over `max_bytes` is
        `query_too_big` and never held here."""
        statement = readonly.check(sql)
        if db not in ("ref", "work"):
            raise RunError("no_such_db", "only ref and work can be queried")
        wrapped = (
            "SELECT coalesce(json_agg(oom_r), '[]'::json) FROM "
            f"(SELECT * FROM ({statement}\n) AS oom_q LIMIT {max(0, int(limit))}) AS oom_r"
        )
        ms = max(1, int(timeout_ms))
        opts = f"-c default_transaction_read_only=on -c statement_timeout={ms}"
        try:
            proc = self.exec(
                job_dir,
                *("psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", READER, "-d", db),
                *("-c", wrapped),
                env={"PGOPTIONS": opts},
                user="postgres",
                timeout=ms / 1000 + 60,
                check=False,
                read_cap=max_bytes,
            )
        except DockerTimeout:
            raise RunError("query_timeout", f"the query ran longer than {ms} ms") from None
        if proc.returncode != 0:
            message = logtail.redact(streams.last_line(proc.stderr or proc.stdout or ""))
            if "read-only transaction" in message:
                raise RunError("not_read_only", message)
            if "statement timeout" in message:
                raise RunError("query_timeout", message)
            raise RunError("query_failed", message)
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            raise RunError("query_failed", "the query's answer was not one JSON value") from None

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

    def make_demo(self, job_dir: Path, series: str, modules: list[str], script: str = "") -> None:
        """A fresh `work` database with Odoo's demo data, for the test set.

        `script`, when given, runs in `odoo shell` afterwards (records of a
        customer's kind: no xml id). It must commit.
        """
        job_dir = Path(job_dir)
        self.start(job_dir)
        for sql in (
            "DROP DATABASE IF EXISTS work WITH (FORCE)",
            f"CREATE DATABASE work OWNER {OWNER}",
        ):
            self.psql(job_dir, "postgres", sql, reason="restore_failed", single=False)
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
        try:
            proc = self.exec(
                job_dir,
                *("psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-U", OWNER, "-d", "work"),
                *("--single-transaction", "-c", sql),
                env={"PGOPTIONS": f"-c statement_timeout={FIX_TIMEOUT_MS}"},
                user="postgres",
                timeout=FIX_TIMEOUT_MS / 1000 + 300,
                check=False,
            )
        except DockerTimeout:
            fh.write(f"ERROR oom: the SQL ran longer than {FIX_TIMEOUT_MS // 1000} s, stopped\n")
            return False
        except RunError as exc:
            fh.write(f"ERROR oom: the SQL could not be sent ({exc.detail})\n")
            return False
        fh.write(proc.stdout or "")
        fh.write(proc.stderr or "")
        if proc.returncode != 0:
            fh.write(
                f"ERROR oom: the SQL stopped (exit {proc.returncode}), nothing of it was kept\n"
            )
        return proc.returncode == 0

    def _own(self, job_dir: Path, sql: str):
        return lambda fh: self._sql(job_dir, sql, fh)

    def _fix(self, job_dir: Path, fix: Fix, image: str, addons: list[Path]):
        def run(fh) -> bool:
            try:
                if fix.kind == "skip":
                    fh.write(f"oom: own step {fix.body.strip()} left out by the recipe\n")
                    return True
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
        return self.owner_psql(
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

    def _upgrade(self, job_dir, image, ou, oulib, scripts, addons, fh) -> bool:
        args = [*self.db_args(job_dir), "--stop-after-init", "--no-http"]
        args += [
            f"--addons-path={_paths(addons, '/ou', KEEP_AT)}",
            f"--upgrade-path={'/own' if scripts else '/ou/openupgrade_scripts/scripts'}",
            "--update=all",
            "--load=base,web,openupgrade_framework,oom_keep",
            "--log-level=info",
            *fixes.NEUTRALIZE_ARGS,
        ]
        mounts = ("-v", f"{ou}:/ou:ro", "-v", f"{oulib}:/oulib:ro", "-e", "PYTHONPATH=/oulib")
        mounts += KEEP_MOUNT
        if scripts:
            mounts += ("-v", f"{scripts}:/own:ro")
        rc = self.odoo(job_dir, image, args, fh, mounts=mounts, addons=tuple(addons))
        fh.write(f"oom: openupgrade exit {rc}\n")
        return rc == 0 and self._sql(job_dir, FORGET_KEEP, fh)


def _paths(addons: list[Path], *more: str) -> str:
    return ",".join([CORE_ADDONS, *more, *(f"/mnt/addons/{i}" for i in range(len(addons)))])


def _work_is_ref(job_dir: Path, value: bool | None = None) -> bool:
    """Whether `work` is still the plain copy of `ref` the restore made; set it with `value`."""
    marker = Path(job_dir) / WORK_IS_REF
    if value is True:
        marker.touch()
    elif value is False:
        marker.unlink(missing_ok=True)
    return marker.exists()


def _log(job_dir: Path, name: str) -> Path:
    folder = Path(job_dir) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name
