"""The Docker plumbing under `DockerRunner`: names, images, PostgreSQL, checkouts.

Per job (job id = the job folder's name) everything carries the label
`oom.job=<id>` and a name starting with `oom-<id>`:

- network `oom-<id>-net`, `--internal`: the containers reach each other by
  name and nothing else (no way out to the internet or the worker's network);
- container `oom-<id>-db`, PostgreSQL, its data on volume `oom-<id>-pg`, and
  the Odoo data volume `oom-<id>-data` mounted at `/var/lib/odoo`, so file
  copies (filestore snapshots) run inside it with `docker exec`;
- container `oom-<id>-odoo`, the Odoo of one step (a hop, an uninstall, the
  demo database), removed when the step ends.

Roles in that PostgreSQL: `oom_admin`, the image's superuser, reached only
over the container's socket with `docker exec --user postgres` (databases
made, copied and dropped, roles); `odoo`, NOSUPERUSER NOCREATEDB
NOCREATEROLE, the owner of every job database: the restore, Odoo,
OpenUpgrade, the fixes and `pg_dump` all run as it, so what a dump asks
of the server is what an owner may do (isolation.py, dumpguard.py);
`oom_reader` for the queries. Trusted extensions (pg_trgm, unaccent) the
dump creates itself, as the owner, so its `COMMENT ON EXTENSION` works.

Every `docker` call has a deadline: `CONTROL_TIMEOUT` unless the step names
its own (a copy of a database, a chown, a hop). Past it the call is stopped
and the step fails with its reason (`DockerTimeout`, a `RunError`).
"""

import ipaddress
import re
import secrets
import subprocess
import time
from pathlib import Path

from . import RunError, dumpguard, isolation
from .checkouts import DATA_DIR, OPENUPGRADELIB_COMMIT, Checkouts  # noqa: F401
from .streams import last_line

MIRROR = "mirror.gcr.io/library"
CORE_ADDONS = "/usr/lib/python3/dist-packages/odoo/addons"
DATA = "/var/lib/odoo"
FILESTORE = f"{DATA}/filestore"
READER = "oom_reader"
# Pinned to a patch release: psql 16.10 on reads `\restrict`, which the restore relies on
# (dumpguard.py). 16.16 measured 2026-12-21 (docs/spikes/restore_isolation.md).
POSTGRES = "16.16"
ADMIN = "oom_admin"  # the image's superuser, over the socket only
OWNER = "odoo"  # owns the job databases; no superuser
HOP_TIMEOUT = 8 * 3600
JOB_MEMORY = "12g"  # per job container; swap is held to the same, so none
JOB_CPUS = 6.0
JOB_PIDS = 4096
CONTROL_TIMEOUT = 600  # docker inspect, rm, a short psql: seconds
COPY_TIMEOUT = 2 * 3600  # a database and its filestore copied
CHOWN_TIMEOUT = 3600
KILLED = 137  # 128 + SIGKILL: Odoo never ends itself that way
KILLED_WHY = "Odoo was stopped from outside, or needed more memory than the {} a job may use."
_JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,40}$")


class DockerTimeout(RunError):
    """A docker call that did not finish in time; the client was killed."""


class DockerBase(Checkouts):
    def __init__(
        self,
        cache_dir: Path | None = None,
        image_prefix: str = MIRROR,
        postgres: str = POSTGRES,
        openupgradelib_commit: str = OPENUPGRADELIB_COMMIT,
        hop_timeout: int = HOP_TIMEOUT,
        memory: str = JOB_MEMORY,
        cpus: float = JOB_CPUS,
        runtime: str = "",
        trial: bool = False,
    ):
        self.cache = Path(cache_dir or Path.home() / ".cache" / "odoo-open-migrate")
        self.prefix = image_prefix.rstrip("/")
        self.postgres = postgres
        self.oulib_commit = openupgradelib_commit
        self.hop_timeout = hop_timeout
        self.memory = memory
        self.cpus = cpus
        self.runtime = isolation.check_runtime_name(runtime)
        self.trial = trial  # also run the hop to hops.TRIAL; no setting of `serve` sets it
        self._docker_ok = False
        self._ncpu: int | None = None

    def limits(self, caps: tuple[str, ...] = isolation.ODOO_CAPS) -> list[str]:
        """What one job container may take: processes, memory (no swap), CPUs; and
        `isolation.flags`: no capability but `caps`, no setuid gains, the runtime.

        Docker refuses more CPUs than the host has, so the CPUs are at most the host's.
        """
        if self._ncpu is None:
            out = self.docker("info", "--format", "{{.NCPU}}", check=False).stdout or ""
            self._ncpu = int(out.strip()) if out.strip().isdigit() else 0
        cpus = min(self.cpus, self._ncpu) if self._ncpu else self.cpus
        return [
            *("--pids-limit", str(JOB_PIDS)),
            *("--memory", self.memory, "--memory-swap", self.memory),
            *("--cpus", f"{cpus:g}"),
            *self.isolated(caps),
        ]

    def isolated(self, caps: tuple[str, ...] = ()) -> list[str]:
        return isolation.flags(caps, self.runtime)

    def check_runtime(self) -> None:
        """`OOM_JOB_RUNTIME`, when set, is one the daemon lists (`runtime_missing`)."""
        if not self.runtime:
            return
        out = self.docker("info", "--format", "{{json .Runtimes}}", check=False).stdout or ""
        if self.runtime not in isolation.runtimes_listed(out):
            raise RunError(
                "runtime_missing",
                f"the Docker daemon has no runtime {self.runtime} (OOM_JOB_RUNTIME); "
                "install it and register it in daemon.json",
            )

    # -- docker -------------------------------------------------------------

    def docker(
        self,
        *args: str,
        input: str | None = None,
        stdout=subprocess.PIPE,
        timeout: float = CONTROL_TIMEOUT,
        check: bool = True,
        reason: str = "docker_failed",
        log_cap: int = 0,
    ) -> subprocess.CompletedProcess:
        """`docker <args>` within `timeout` seconds. Output to `stdout` (a log file) or captured;
        into a log file at most `log_cap` bytes when given (isolation.copy_capped)."""
        captured = stdout is subprocess.PIPE
        stdin = None if input is not None else subprocess.DEVNULL
        try:
            if log_cap and not captured:
                proc = isolation.run_capped(
                    ["docker", *args], stdout, log_cap,
                    input=input, stdin=stdin, text=True, timeout=timeout,
                )  # fmt: skip
            else:
                proc = subprocess.run(
                    ["docker", *args],
                    input=input,
                    stdin=stdin,
                    stdout=stdout,
                    stderr=subprocess.PIPE if captured else subprocess.STDOUT,
                    text=True,
                    timeout=timeout,
                )
        except FileNotFoundError:
            raise RunError("docker_missing", "the docker command is not installed") from None
        except subprocess.TimeoutExpired:
            what = args[0] if args else "docker"
            raise DockerTimeout(
                reason, f"docker {what} did not finish within {int(timeout)} s"
            ) from None
        except OSError as exc:  # an argument too long for the kernel, among others
            raise RunError(reason, f"docker could not be started ({exc.strerror})") from None
        if check and proc.returncode != 0:
            raise RunError(reason, last_line(proc.stderr or proc.stdout or ""))
        return proc

    def check_docker(self) -> None:
        if not self._docker_ok:
            if self.docker("info", "--format", "{{.ServerVersion}}", check=False).returncode:
                raise RunError("docker_missing", "the Docker daemon does not answer")
            self._docker_ok = True

    def check_mounts(self, *folders: Path) -> None:
        """The daemon sees each folder at the path this process sees it.

        The job containers bind-mount folders under the jobs and cache folders by
        their path here. In a container that talks to the host's daemon, each must
        be mounted at the same path on the host (docs/deploy.md); a file written
        here is read back through the daemon to prove it.
        """
        image = self.image(f"postgres:{self.postgres}")
        for folder in folders:
            path = Path(folder).resolve()
            path.mkdir(parents=True, exist_ok=True)
            token = secrets.token_hex(16)
            probe = path / ".oom-mount-probe"
            probe.write_text(token)
            try:
                proc = self.docker(
                    # --mount, not -v: a path the host does not have is an error, not made
                    *("run", "--rm", "--network", "none", *self.isolated(), "--mount"),
                    f"type=bind,source={path},target=/probe,readonly",
                    *("--entrypoint", "cat", image, "/probe/.oom-mount-probe"),
                    check=False,
                )
            finally:
                probe.unlink(missing_ok=True)
            if proc.returncode != 0 or (proc.stdout or "").strip() != token:
                raise RunError(
                    "mount_mismatch",
                    f"the Docker daemon does not see {path} as this process does: "
                    "mount it at the same path on the host and in the container",
                )

    def image(self, name: str) -> str:
        """`<prefix>/<name>`, pulled when it is not here yet."""
        ref = f"{self.prefix}/{name}"
        self.check_docker()
        if self.docker("image", "inspect", ref, check=False).returncode != 0:
            self.docker("pull", "-q", ref, reason="image_pull_failed", timeout=3600)
        return ref

    @staticmethod
    def names(job_dir: Path) -> dict[str, str]:
        job_id = Path(job_dir).name
        if not _JOB_ID.match(job_id):
            raise ValueError(f"{job_id!r} cannot name a Docker container")
        base = f"oom-{job_id}"
        return {
            "net": f"{base}-net",
            "db": f"{base}-db",
            "pg": f"{base}-pg",
            "data": f"{base}-data",
            "odoo": f"{base}-odoo",
            "label": f"oom.job={job_id}",
        }

    def exec(
        self,
        job_dir: Path,
        *cmd: str,
        input: str | None = None,
        env: dict[str, str] | None = None,
        user: str = "",
        timeout: float = CONTROL_TIMEOUT,
        check: bool = True,
        reason: str = "docker_failed",
    ) -> subprocess.CompletedProcess:
        """A command in the job's PostgreSQL container."""
        flags = [a for k, v in (env or {}).items() for a in ("-e", f"{k}={v}")]
        if user:
            flags += ["--user", user]
        if input is not None:
            flags.insert(0, "-i")
        db = self.names(job_dir)["db"]
        return self.docker(
            "exec", *flags, db, *cmd, input=input, timeout=timeout, check=check, reason=reason
        )

    def psql(
        self,
        job_dir: Path,
        db: str,
        sql: str,
        *,
        reason: str,
        single: bool = True,
        timeout: float = CONTROL_TIMEOUT,
    ) -> str:
        """SQL as the admin (the superuser, over the socket) on the `postgres` maintenance
        database only, stopping at the first error; one transaction unless `single=False`.

        Never on a job database: a dump can make `ir_module_module` a view over a
        function, and a function runs with its caller's rights. What reads or writes a
        job database is `owner_psql`. The SQL goes as `psql -c`, which sends it to the
        server as it is: no psql meta-command in it is read (readonly.py has the why)."""
        if db != "postgres":
            raise ValueError(f"the superuser does not touch the job database {db!r}")
        return self._psql(job_dir, ADMIN, db, sql, reason=reason, single=single, timeout=timeout)

    def owner_psql(
        self,
        job_dir: Path,
        db: str,
        sql: str,
        *,
        reason: str,
        single: bool = True,
        timeout: float = CONTROL_TIMEOUT,
    ) -> str:
        """SQL as the job databases' owner (no superuser): every query on ref, work, a snapshot."""
        return self._psql(job_dir, OWNER, db, sql, reason=reason, single=single, timeout=timeout)

    def admin_extension(self, job_dir: Path, db: str, name: str) -> None:
        """One of dumpguard's `MADE_BY_ADMIN`, made by the admin in a job database that is
        still empty (just made from template1, before the restore): nothing of the
        customer's is there yet for the extension's script to run into."""
        if name not in dumpguard.MADE_BY_ADMIN:
            raise ValueError(f"{name!r} is not an extension the admin makes")
        sql = f"CREATE EXTENSION IF NOT EXISTS {name} WITH SCHEMA public"
        self._psql(
            job_dir, ADMIN, db, sql, reason="restore_failed", single=True, timeout=CONTROL_TIMEOUT
        )

    def _psql(self, job_dir, role, db, sql, *, reason, single, timeout) -> str:
        args = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-U", role, "-d", db]
        if single:
            args.append("--single-transaction")
        return self.exec(
            job_dir, *args, "-c", sql, user="postgres", timeout=timeout, reason=reason
        ).stdout

    def sh(self, job_dir: Path, script: str, *, reason: str, timeout: float = CONTROL_TIMEOUT):
        self.exec(job_dir, "sh", "-ec", script, timeout=timeout, reason=reason)

    def start(self, job_dir: Path) -> None:
        """The job's network, volumes and PostgreSQL, started once."""
        n = self.names(job_dir)
        self.check_docker()
        state = self.docker("inspect", "-f", "{{.State.Running}}", n["db"], check=False)
        if state.returncode == 0 and state.stdout.strip() == "true":
            self._check_admin(job_dir)
            return
        image = self.image(f"postgres:{self.postgres}")
        if self.docker("network", "inspect", n["net"], check=False).returncode != 0:
            self.docker(
                *("network", "create", "--internal", "--label", n["label"], n["net"]),
                reason="restore_failed",
            )
        for vol in (n["pg"], n["data"]):
            self.docker("volume", "create", "--label", n["label"], vol, reason="restore_failed")
        self.docker("rm", "-f", n["db"], check=False)
        self.docker(
            *("run", "-d", "--name", n["db"], "--network", n["net"], "--label", n["label"]),
            *self.limits(isolation.DB_CAPS),
            # The admin is reached over the socket only; its password is never needed again.
            *("-e", f"POSTGRES_USER={ADMIN}", "-e", f"POSTGRES_PASSWORD={secrets.token_hex(24)}"),
            *("-v", f"{n['pg']}:/var/lib/postgresql/data", "-v", f"{n['data']}:{DATA}"),
            image,
            reason="restore_failed",
        )
        # On its first start the image runs a server on the socket only; TCP is the real one.
        for _ in range(120):
            ready = self.exec(job_dir, "pg_isready", "-h", "127.0.0.1", "-U", ADMIN, check=False)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RunError("restore_failed", "PostgreSQL did not start within two minutes")
        self._check_admin(job_dir)
        role = (
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{OWNER}') THEN "
            f"CREATE ROLE {OWNER} LOGIN PASSWORD '{OWNER}' "
            "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; END IF; END $$; "
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{READER}') THEN "
            f"CREATE ROLE {READER} LOGIN NOSUPERUSER IN ROLE pg_read_all_data; END IF; END $$; "
            # The role reads only, whatever its connection asks for at the start.
            f"ALTER ROLE {READER} SET default_transaction_read_only = on;"
        )
        self.psql(job_dir, "postgres", role, reason="restore_failed")
        self.sh(job_dir, f"mkdir -p {FILESTORE}", reason="restore_failed")

    def _check_admin(self, job_dir: Path) -> None:
        """`job_from_older_version`: a job's PostgreSQL made before the admin role existed
        (its `odoo` is the superuser), kept across a deploy on its volume."""
        probe = self.exec(
            job_dir,
            *("psql", "-X", "-q", "-At", "-U", ADMIN, "-d", "postgres", "-c", "SELECT 1"),
            user="postgres",
            check=False,
        )
        if probe.returncode != 0 and f'role "{ADMIN}" does not exist' in (probe.stderr or ""):
            raise RunError(
                "job_from_older_version",
                "This upgrade was started by an older version of the tool. "
                "Start the upgrade again.",
            )

    def databases(self, job_dir: Path) -> set[str]:
        out = self.psql(
            job_dir, "postgres", "SELECT datname FROM pg_database", reason="snapshot_failed"
        )
        return set(out.split())

    def copy_db(self, job_dir: Path, source: str, target: str, *, reason: str) -> None:
        """`target` becomes a copy of `source`, database and filestore.

        The database file by file (`STRATEGY FILE_COPY`, PostgreSQL 15 on: no
        WAL for every page, a 20 GiB database copies at disk speed). The
        filestore as hard links (`cp -al`): Odoo names a file by its checksum
        and never writes into one again, it only adds and removes files, so
        a link is as good as a copy and costs no space.
        """
        create = f'CREATE DATABASE "{target}" OWNER {OWNER} TEMPLATE "{source}"'
        if self._pg_major() >= 15:
            create += " STRATEGY FILE_COPY"
        for sql in (f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)', create):
            self.psql(job_dir, "postgres", sql, reason=reason, single=False, timeout=COPY_TIMEOUT)
        fs = FILESTORE
        script = f"rm -rf {fs}/{target}; mkdir -p {fs}/{source}; cp -al {fs}/{source} {fs}/{target}"
        self.sh(job_dir, script, reason=reason, timeout=COPY_TIMEOUT)

    def _pg_major(self) -> int:
        match = re.match(r"\d+", self.postgres)
        return int(match.group(0)) if match else 0

    def odoo(
        self,
        job_dir: Path,
        image: str,
        args: list[str],
        fh,
        *,
        mounts: tuple[str, ...] = (),
        addons: tuple[Path, ...] = (),
        input: str = "",
        db: str = "work",
    ) -> int:
        """`odoo <args>` in `image` on the job's network, output to the log; the exit code."""
        n = self.names(job_dir)
        # The images do not agree on the odoo user's uid (101 on 16 and 17, 100 on 18 and 19).
        # Only what Odoo writes to is handed over: `db`'s filestore, its sessions and addons
        # folders, and the two folders it creates them in; not ref nor the snapshots.
        mine = f"{FILESTORE}/{db} {DATA}/sessions {DATA}/addons"
        chown = (
            f"mkdir -p {mine} && chown odoo:odoo {DATA} {FILESTORE} && chown -R odoo:odoo {mine}"
        )
        self.docker(
            *("run", "--rm", "--network", "none", "--label", n["label"]),
            *self.isolated(isolation.CHOWN_CAPS),
            *("-v", f"{n['data']}:{DATA}"),
            *("--user", "root", "--entrypoint", "sh", image, "-ec", chown),
            timeout=CHOWN_TIMEOUT,
            check=False,
        )
        self.docker("rm", "-f", n["odoo"], check=False)
        extra = [
            a
            for i, p in enumerate(addons)
            for a in ("-v", f"{Path(p).resolve()}:/mnt/addons/{i}:ro")
        ]
        cmd = [
            *(
                "run",
                "--rm",
                "-i",
                "--name",
                n["odoo"],
                "--label",
                n["label"],
                "--network",
                n["net"],
            ),
            *self.limits(),
            *self.db_host_entry(job_dir),
            *("-v", f"{n['data']}:{DATA}", *mounts, *extra),
            *("--entrypoint", "/usr/bin/odoo", image, *args),
        ]
        fh.flush()
        try:
            proc = self.docker(
                *cmd,
                input=input,
                stdout=fh,
                check=False,
                timeout=self.hop_timeout,
                log_cap=isolation.MAX_LOG_BYTES,
            )
        except DockerTimeout:
            self.docker("rm", "-f", n["odoo"], check=False)
            fh.write(f"ERROR oom: stopped after {self.hop_timeout} s\n")
            return -1
        if proc.returncode == KILLED:  # nobody can approve a fix for that; a retry can cure it
            fh.write("ERROR oom: the container was killed\n")
            raise RunError("container_killed", KILLED_WHY.format(self.memory))
        return proc.returncode

    def db_host_entry(self, job_dir: Path) -> list[str]:
        """Under a runtime of its own, the database's name as an /etc/hosts line.

        gVisor has its own network stack, which Docker's DNS on the job network
        does not answer (measured 2026-12-21, runsc 20261214.0: the name does not
        resolve, the address answers)."""
        if not self.runtime:
            return []
        db = self.names(job_dir)["db"]
        fmt = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        out = (self.docker("inspect", "-f", fmt, db, check=False).stdout or "").strip()
        try:
            address = str(ipaddress.ip_address(out))
        except ValueError:
            raise RunError(
                "docker_failed", f"the job's PostgreSQL has no address ({out[:40]!r})"
            ) from None
        return ["--add-host", f"{db}:{address}"]

    def db_args(self, job_dir: Path, name: str = "work") -> list[str]:
        db = self.names(job_dir)["db"]
        return [
            f"--db_host={db}",
            f"--db_user={OWNER}",
            f"--db_password={OWNER}",
            "-d",
            name,
            f"--data-dir={DATA}",
            # One process, no cron thread: nothing of the customer's runs on its own.
            "--workers=0",
            "--max-cron-threads=0",
        ]
