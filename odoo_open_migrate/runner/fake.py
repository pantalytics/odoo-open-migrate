"""A runner that pretends: for tests and for trying the tool's screens.

`FakeRunner` keeps the "databases" as copies of the backup zip under
`<job>/fake/`, sleeps a little per hop, and can be told to fail one hop until
an approved fix for that hop exists. `pack` writes the zip again with a
manifest that says the target version. Nothing here touches PostgreSQL or
Docker.

`FakeAgent` proposes one fixed fix and answers the chat with one sentence, so
the screens can be clicked through without an AI key. Only `serve --fake`
uses it.
"""

import json
import shutil
import time
import zipfile
from pathlib import Path

from ..recipe import Fix
from . import HopResult, RunError

FAKE_ERROR = (
    "INFO odoo.modules.migration: module account: running migration scripts\n"
    'ERROR odoo.sql_db: column "x_old_ref" of relation "res_partner" does not exist\n'
)


class FakeRunner:
    def __init__(self, delay: float = 0.0, fail_hop: str | None = None, stubborn: bool = False):
        self.delay = delay  # seconds per hop
        self.fail_hop = fail_hop  # "17.0 to 18.0": fails until an approved fix for it exists
        self.stubborn = stubborn  # True: no fix helps, for the tries limit
        self.calls: list[tuple] = []

    def _dir(self, job_dir: Path) -> Path:
        return Path(job_dir) / "fake"

    def restore(self, job_dir: Path, backup_zip: Path) -> None:
        self.calls.append(("restore",))
        if not Path(backup_zip).exists():
            raise RunError("restore_failed", "the backup zip is not there")
        folder = self._dir(job_dir)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(backup_zip, folder / "ref.zip")
        shutil.copy(backup_zip, folder / "work.zip")

    def snapshot(self, job_dir: Path, n: int) -> None:
        self.calls.append(("snapshot", n))
        folder = self._dir(job_dir)
        shutil.copy(folder / "work.zip", folder / f"snap_{n}.zip")

    def rollback(self, job_dir: Path, n: int) -> None:
        self.calls.append(("rollback", n))
        folder = self._dir(job_dir)
        snap = folder / f"snap_{n}.zip"
        if not snap.exists():
            raise RunError("no_snapshot", f"there is no snapshot {n} to go back to")
        shutil.copy(snap, folder / "work.zip")

    def hop(
        self,
        job_dir: Path,
        hop: tuple[str, str],
        fixes_pre: list[Fix],
        fixes_post: list[Fix],
        addons: list[Path],
    ) -> HopResult:
        label = f"{hop[0]} to {hop[1]}"
        self.calls.append(("hop", label, len(fixes_pre) + len(fixes_post)))
        started = time.monotonic()
        time.sleep(self.delay)
        logs = Path(job_dir) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log = logs / f"{hop[0]}-{hop[1]}.log"
        fixes = [f for f in fixes_pre + fixes_post if f.hop == label]
        lines = [f"INFO odoo: upgrading {label}"]
        lines += [f"INFO migrate: fix {f.id} ({f.when} {f.kind})" for f in fixes]
        # A person's fix (an app left out) is not a fix for the failure.
        fixed = any(f.by == "agent" for f in fixes) and not self.stubborn
        fails = label == self.fail_hop and not fixed
        if fails:
            lines += FAKE_ERROR.splitlines()
        else:
            lines.append(f"INFO odoo: {label} done")
        with log.open("a") as out:
            out.write("\n".join(lines) + "\n")
        tail = FAKE_ERROR if fails else ""
        return HopResult(ok=not fails, seconds=time.monotonic() - started, log=log, error_tail=tail)

    def strip(self, job_dir, source, modules, fixes_pre, fixes_post) -> HopResult:
        return self._step(job_dir, "strip", source, "enterprise-community.log")

    def open_apps(
        self, job_dir, target, install, repos, loads, fixes_pre, fixes_post, addons, update,
    ) -> HopResult:  # fmt: skip
        with zipfile.ZipFile(Path(job_dir) / "left_behind.zip", "w") as zf:
            zf.writestr("fields.csv", "model,field,label\n")
        return self._step(job_dir, "open_apps", target, "open-apps.log")

    def same_version(self, job_dir, target, fixes_pre, fixes_post, addons) -> HopResult:
        given, out = [p.name for p in addons], [f.body for f in fixes_pre if f.kind == "uninstall"]
        return self._step(job_dir, "same_version", target, "same-version.log", given, out)

    def _step(self, job_dir: Path, name: str, series: str, log_name: str, *more) -> HopResult:
        self.calls.append((name, series, *more))
        time.sleep(self.delay)
        log = Path(job_dir) / "logs" / log_name
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f"INFO odoo: {name} done\n")
        return HopResult(ok=True, seconds=self.delay, log=log)

    def settled(self, job_dir: Path) -> dict:
        return {"tables": [], "views": [], "files": 0, "installed": []}

    def screens(self, job_dir: Path, target: str, addons: list[Path], gone: dict) -> dict:
        self.calls.append(("screens", target))
        return {"views": [], "actions": [], "refs": [], "pages": [], "looked": {}}

    def query(
        self, job_dir: Path, db: str, sql: str, limit: int = 50, timeout_ms: int = 60_000,
        max_bytes: int = 32 << 20,
    ) -> list[dict]:  # fmt: skip
        self.calls.append(("query", db, sql))
        # An empty database, attachments included: the quality checks have nothing to compare.
        return [{"t": "ir_attachment", "r": 0}] if "SELECT c.relname AS t, c.rel" in sql else []

    def copies(self, job_dir, live_zip, test_zip, version, addons) -> dict:
        self.calls.append(("copies", version, [p.name for p in addons]))
        self.pack(job_dir, live_zip, version)
        self.pack(job_dir, test_zip, version)
        starts = {"mail_servers": 1, "scheduled_actions": 12, "payment_providers": 0}
        return {"starts": starts, "was_test_copy": False}

    def pack(self, job_dir: Path, out_zip: Path, version: str) -> None:
        self.calls.append(("pack", version))
        major = int(version.split(".")[0])
        with (
            zipfile.ZipFile(self._dir(job_dir) / "work.zip") as src,
            zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as dst,
        ):
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "manifest.json":
                    manifest = json.loads(data)
                    manifest |= {
                        "version": version,
                        "major_version": version,
                        "version_info": [major, 0, 0, "final", 0, ""],
                    }
                    data = json.dumps(manifest, indent=1).encode()
                dst.writestr(item, data)

    def cleanup(self, job_dir: Path) -> None:
        self.calls.append(("cleanup",))
        shutil.rmtree(self._dir(job_dir), ignore_errors=True)


class FakeAgent:
    """Proposes one fixed SQL fix and answers in one sentence. For `serve --fake`.

    Like `agent.Agent`, it writes its turns into the job it is given.
    """

    def propose(self, job, tools) -> Fix | None:
        tools.read_log(job.hop, 40)
        job.chat.append({"role": "ai", "text": "An old custom field is missing. Shall I?"})
        return Fix(
            hop=job.hop,
            when="pre",
            kind="sql",
            body="ALTER TABLE res_partner ADD COLUMN IF NOT EXISTS x_old_ref varchar;",
            why="An old custom field is missing. Add the column back so the upgrade can read it.",
        )

    def answer(self, job, text, tools) -> tuple[str, Fix | None]:
        reply = (
            "The upgrade script reads x_old_ref, a field your old Odoo had. "
            "Adding the empty column lets it continue; no data changes."
        )
        job.chat += [{"role": "person", "text": text}, {"role": "ai", "text": reply}]
        return reply, None
