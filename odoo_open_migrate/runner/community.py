"""The steps that are not a version hop (community/steps.py): Enterprise to Community, and
the one of a backup that is on the target already.

Enterprise's code is never here: the strip is our SQL and Community's own `odoo shell`,
on the series the backup is on. The open apps come from their repositories at a pinned
commit (community/repos.json).
"""

import hashlib
import json
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from .. import community
from ..backup import MAX_UNPACKED
from ..backup_dump import STUDIO
from ..community import code as code_mod
from ..community import plan as plan_mod
from ..recipe import Fix, module_name
from . import HopResult, RunError, fixes, logtail, streams
from .dockerbase import CORE_ADDONS, DATA
from .screens import FORGET_KEEP, KEEP_AT, LOADED_WITH

HERE = Path(community.__file__).parent
LEFT_BEHIND = "left_behind.zip"  # in the job folder: what did not come along
IN_VOLUME = "oom_left_behind.zip"  # the same, where settle.py writes it
SETTLED = "settled.json"
FETCH_FAILED = "open_app_fetch_failed"  # GitHub or PyPI did not answer: a retry can help
LEFT_BEHIND_REFUSED = "left_behind_refused"  # not one regular file, or too large
KEEP_LOAD = ("--load=base,web,oom_keep",)
PIP_TIMEOUT = 900
COPY_TIMEOUT = 2 * 3600
_LOAD = re.compile(r"^OOM load (\{.*\})$", re.M)
_SETTLE = re.compile(r"^OOM settle (\{.*\})$", re.M)


def script(*parts: str) -> str:
    """Shell input that runs `parts` as one script, not as lines typed at a prompt."""
    return f"exec(compile({chr(10).join(parts)!r}, 'oom', 'exec'), globals())\n"


def strip_sql(modules: list[str]) -> str:
    names = ", ".join(f"('{module_name(m)}')" for m in modules)
    return (
        "DROP SCHEMA IF EXISTS oom_enterprise CASCADE; CREATE SCHEMA oom_enterprise;\n"
        "CREATE TABLE oom_enterprise.off (name text PRIMARY KEY);\n"
        f"INSERT INTO oom_enterprise.off VALUES {names};\n" + (HERE / "strip.sql").read_text()
    )


class CommunitySteps:
    """Mixed into `DockerRunner`."""

    def run_steps(self, job_dir: Path, log: Path, todo: list[tuple[str, Callable]]) -> HopResult:
        """The steps in order, all in one log; the first that fails ends it."""
        started = time.monotonic()
        with log.open("w") as fh:
            for name, step in todo:
                fh.write(f"=== oom: {name}\n")
                fh.flush()
                offset = fh.tell()
                if not step(fh):
                    fh.write(f"=== oom: {name} failed\n")
                    fh.flush()
                    tail = logtail.error_tail_file(log, offset)
                    return HopResult(False, time.monotonic() - started, log, tail)
            fh.write("=== oom: hop done\n")
        return HopResult(True, time.monotonic() - started, log)

    def strip(
        self,
        job_dir: Path,
        source: str,
        modules: list[str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
    ) -> HopResult:
        """Take Enterprise's `modules` off `work`, on `source`, the series it is on."""
        job_dir, image = Path(job_dir), self.image(f"odoo:{source}")
        self.start(job_dir)
        self.changed(job_dir)
        todo = self._fixes(job_dir, fixes_pre, image, [], "pre")
        todo += [
            ("Enterprise off", self._own(job_dir, strip_sql(modules))),
            ("Enterprise's screens and rights", self._shell(job_dir, image, [], "strip_records")),
        ]
        todo += self._fixes(job_dir, fixes_post, image, [], "post")
        return self._wrapped(job_dir, logtail.STRIP_LOG, todo)

    def open_apps(
        self,
        job_dir: Path,
        target: str,
        install: list[str],
        repos: list[str],
        loads: list[str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
        update: bool,
    ) -> HopResult:
        """Install the open apps on `work` and put Enterprise's data in them. One the backup has
        nothing for is left out (`WITH` in community/plan.py).

        `update`: also update every module, for a backup that was on the target already
        (OpenUpgrade's last hop did so for the others). Enterprise's modules changed
        Community's own records, a menu's place for one, and only an update puts those back.
        It also writes Odoo's views over the ones the customer edited: strip.sql saved
        those, settle.py puts back what still fits (docs/enterprise.md).
        What was installed from where and what did not come along is in `settled(job_dir)`
        afterwards.
        """
        job_dir, image = Path(job_dir), self.image(f"odoo:{target}")
        folder = job_dir / "open" / "addons"
        self.start(job_dir)
        plan = self._wanted(job_dir, plan_mod.Plan(install, repos, loads))
        left_out = {*install} - {*plan.install}
        install, repos, loads = plan.install, plan.repos, plan.loads
        pinned = code_mod.pins()["repos"]
        found = {}
        for url in repos:
            if url not in pinned:
                raise RunError(code_mod.REASON, f"{url} has no pinned commit")
            name = "-".join(url.rstrip("/").split("/")[-2:])
            try:
                found[url] = (pinned[url], self.checkout(url, name, pinned[url]))
            except RunError as exc:
                raise RunError(FETCH_FAILED, exc.detail) from None
        install = [*install, *code_mod.beside(install, found, self._installed(job_dir), left_out)]
        modules, packages = code_mod.gather(install, found, self.core_modules(image), folder)
        mounts = self._packages(image, packages)
        self.changed(job_dir)
        (job_dir / SETTLED).unlink(missing_ok=True)
        (job_dir / LEFT_BEHIND).unlink(missing_ok=True)
        paths = [*addons, *([folder] if modules else [])]
        with_code = {"addons": [str(p) for p in paths], "mounts": list(mounts)}
        (job_dir / LOADED_WITH).write_text(json.dumps(with_code))
        given = [module_name(p.name) for p in addons]
        # --init on a module that is there already would write its data over the customer's.
        new = [m for m in install if self._state(job_dir, m) != "installed"]
        todo = self._fixes(job_dir, fixes_pre, image, paths, "pre")
        args = [*self.db_args(job_dir), "--stop-after-init", "--no-http"]
        args += [f"--addons-path={_paths(paths, KEEP_AT)}", *KEEP_LOAD, "--log-level=info"]
        args += [f"--init={','.join(new)}"] if new else []
        args += ["--update=all"] if update else []
        args += fixes.NEUTRALIZE_ARGS
        if new or update:
            todo.append(("install the open apps", self._odoo(job_dir, image, args, mounts, paths)))
            todo.append(("forget our own module", self._own(job_dir, FORGET_KEEP)))
            todo.append(("every app is installed", self._all_in(job_dir, [*install, *given])))
        for name in loads:
            text = plan_mod.load_script(name)
            todo.append((f"load {name}", self._shell(job_dir, image, paths, text=text, m=mounts)))
        todo.append(("own fields", self._shell(job_dir, image, paths, "own_fields", m=mounts)))
        todo.append(("settle", self._shell(job_dir, image, paths, "settle", m=mounts)))
        todo += self._fixes(job_dir, fixes_post, image, paths, "post")
        result = self._wrapped(job_dir, "open-apps.log", todo)
        if result.ok:
            self._keep_settled(job_dir, result.log, modules, packages)
        return result

    def same_version(
        self,
        job_dir: Path,
        target: str,
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
    ) -> HopResult:
        """Load `work`, on `target` already, once with Odoo and the code of its apps.

        Only the apps in `addons` are updated, to the code given. Not `--update=all`: that
        writes Odoo's own data again over what the customer changed in it (a standard view),
        and no version change asks for it (docs/spikes/same_version.md).
        """
        job_dir, image = Path(job_dir), self.image(f"odoo:{target}")
        self.start(job_dir)
        self.changed(job_dir)
        given = [module_name(p.name) for p in addons]
        args = [*self.db_args(job_dir), "--stop-after-init", "--no-http"]
        args += [f"--addons-path={_paths(addons, KEEP_AT)}", *KEEP_LOAD, "--log-level=info"]
        args += fixes.NEUTRALIZE_ARGS
        args += [f"--update={','.join(given)}"] if given else []
        # An app left out goes without the new code of the others: that has fields the database
        # has no column for until its app is updated below.
        todo = self._fixes(job_dir, fixes_pre, image, [], "pre")
        todo += [
            ("every app has its code", self._all_coded(job_dir, image, given)),
            ("load the database", self._odoo(job_dir, image, args, (), addons)),
            ("forget our own module", self._own(job_dir, FORGET_KEEP)),
            ("every app is installed", self._all_in(job_dir, given)),
        ]
        todo += self._fixes(job_dir, fixes_post, image, addons, "post")
        return self._wrapped(job_dir, logtail.SAME_LOG, todo)

    def settled(self, job_dir: Path) -> dict:
        path = Path(job_dir) / SETTLED
        return json.loads(path.read_text()) if path.exists() else {}

    # -- parts -------------------------------------------------------------------

    def _wanted(self, job_dir: Path, plan: plan_mod.Plan) -> plan_mod.Plan:
        def ask(sql: str):
            return json.loads(self.owner_psql(job_dir, "work", sql, reason="docker_failed"))

        if not set(plan.install) & set(plan_mod.WITH):
            return plan
        return plan_mod.only(plan, ask(plan_mod.question(plan.install, ask(plan_mod.COLUMNS))))

    def _installed(self, job_dir: Path) -> set[str]:
        sql = "SELECT json_agg(name) FROM ir_module_module WHERE state = 'installed'"
        return set(json.loads(self.owner_psql(job_dir, "work", sql, reason="docker_failed")))

    def _wrapped(self, job_dir, name, todo) -> HopResult:
        folder = Path(job_dir) / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        return self.run_steps(job_dir, folder / name, todo)

    def _fixes(self, job_dir, todo, image, addons, when) -> list[tuple[str, Callable]]:
        return [
            (f"{when} fix {f.id} ({f.kind})", self._fix(job_dir, f, image, addons)) for f in todo
        ]

    def _odoo(self, job_dir, image, args, mounts, addons):
        return lambda fh: self.with_keep(job_dir, image, args, fh, mounts=mounts, addons=addons)

    def _shell(self, job_dir, image, addons, name="", text="", m=()):
        """One of our scripts in `odoo shell`; it says `OOM ` when it came to its end."""
        text = text or (HERE / f"{name}.py").read_text()
        parts = [text] if name == "strip_records" else [(HERE / "kept.py").read_text(), text]
        args = ["shell", *self.db_args(job_dir), "--no-http", f"--addons-path={_paths(addons)}"]
        args += ["--log-level=warn", *fixes.NEUTRALIZE_ARGS]

        def run(fh) -> bool:
            start = fh.tell()
            rc = self.odoo(
                job_dir, image, args, fh, mounts=m, addons=tuple(addons), input=script(*parts)
            )
            with open(fh.name, errors="replace") as log:
                log.seek(start)
                ended = any(line.startswith("OOM ") for line in log)
            fh.seek(0, 2)
            if rc == 0 and ended:
                return True
            fh.write(f"ERROR oom: the script did not come to its end (exit {rc})\n")
            return False

        return run

    def _all_in(self, job_dir, names):
        def run(fh) -> bool:
            wrong = [n for n in names if self._state(job_dir, n) != "installed"]
            if wrong:
                fh.write(f"ERROR oom: not installed: {', '.join(wrong)}\n")
            return not wrong

        return run

    def _all_coded(self, job_dir, image, given):
        """Odoo starts without an installed app whose code is missing, and only logs it."""

        def run(fh) -> bool:
            wrong = sorted(self._installed(job_dir) - {*given, STUDIO} - self.core_modules(image))
            if wrong:
                fh.write(f"ERROR oom: no code for: {', '.join(wrong)}\n")
            return not wrong

        return run

    def core_modules(self, image: str) -> set[str]:
        cmd = ["run", "--rm", "--network", "none", *self.isolated(), "--entrypoint", "ls", image]
        return set(self.docker(*cmd, CORE_ADDONS, reason="docker_failed").stdout.split())

    def _packages(self, image: str, packages: list[str]) -> tuple[str, ...]:
        """The pinned Python packages in a folder of the cache, as mount arguments."""
        if not packages:
            return ()
        key = hashlib.sha256("\n".join([image, *packages]).encode()).hexdigest()[:16]
        dest = self.cache / f"python-{key}"
        if not dest.is_dir():
            self.cache.mkdir(parents=True, exist_ok=True)
            # A new folder each time: what a broken install left is the image's user's, and
            # may not be ours to remove.
            tmp = Path(tempfile.mkdtemp(prefix=f".python-{key}-", dir=self.cache))
            tmp.chmod(0o777)  # the image's own user writes here, once
            mount = ("run", "--rm", *self.isolated(), "-e", "HOME=/tmp", "-v", f"{tmp}:/out")
            try:
                self.docker(
                    *(*mount, "--entrypoint", "python3", image, "-m", "pip", "install"),
                    *("--no-cache-dir", "--no-deps", "--only-binary=:all:"),
                    *("--target", "/out", *packages),
                    reason=FETCH_FAILED,
                    timeout=PIP_TIMEOUT,
                )
                tmp.chmod(0o755)
                tmp.rename(dest)
            except (RunError, OSError) as exc:
                empty = ("--entrypoint", "find", image, "/out", "-mindepth", "1", "-delete")
                self.docker(*mount, *empty, check=False)
                shutil.rmtree(tmp, ignore_errors=True)
                # Another job may have put the same packages there in the meantime.
                if isinstance(exc, RunError) or not dest.is_dir():
                    raise
        return ("-v", f"{dest}:/python:ro", "-e", "PYTHONPATH=/python")

    def _keep_settled(self, job_dir, log, modules, packages) -> None:
        text = log.read_text(errors="replace")
        said = _SETTLE.findall(text)
        if not said:
            raise RunError("docker_failed", "the open apps step left no report")
        n = self.names(job_dir)
        inside = f"{DATA}/{IN_VOLUME}"
        cp = ["docker", "cp", f"{n['db']}:{inside}", "-"]
        dest = job_dir / LEFT_BEHIND
        streams.one_file_out(cp, IN_VOLUME, dest, MAX_UNPACKED, COPY_TIMEOUT, LEFT_BEHIND_REFUSED)
        self.exec(job_dir, "rm", "-f", inside, user="root", check=False)
        data = json.loads(said[-1])
        # What a load script could not give a place, in a sentence for the person.
        data["remarks"] = [n for found in _LOAD.findall(text) for n in json.loads(found)["notes"]]
        data["installed"] = code_mod.as_dicts(modules)
        data["python"] = packages
        (job_dir / SETTLED).write_text(json.dumps(data, indent=1))


def _paths(addons: list[Path], *more: str) -> str:
    return ",".join([CORE_ADDONS, *more, *(f"/mnt/addons/{i}" for i in range(len(addons)))])
