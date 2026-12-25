"""Stand-ins for the engine modules built in parallel (modules, sources, compare, agent).

Only the tests use these. They follow the agreed signatures and nothing more,
so the pipeline is tested against the contract, not against an implementation.
"""

import io
import json
import types
import zipfile
from dataclasses import replace

import odoo_open_migrate.pipeline as pipeline_mod
import odoo_open_migrate.resultsteps as resultsteps_mod
import odoo_open_migrate.runsteps as runsteps_mod
from odoo_open_migrate.agent import log_call
from odoo_open_migrate.job import App
from odoo_open_migrate.recipe import Fix

MANIFEST = {
    "odoo_dump": "1",
    "db_name": "demo",
    "version": "16.0",
    "major_version": "16.0",
    "version_info": [16, 0, 0, "final", 0, ""],
    "modules": {
        "base": "16.0.1.3",
        "account": "16.0.1.2",
        "sale": "16.0.1.2",
        "l10n_nl": "16.0.3.0",
        "web_responsive": "16.0.1.0",
        "x_custom_quote": "16.0.1.0",
        "x_theme": "16.0.1.0",
    },
}


def backup_zip(**manifest) -> bytes:
    """A tiny backup zip shaped like Odoo's: dump.sql, filestore/, manifest.json."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(MANIFEST | manifest))
        zf.writestr("dump.sql", "-- demo\n")
        zf.writestr("filestore/ab/ab12", b"x")
    return buf.getvalue()


def module_zip(name: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{name}/__manifest__.py", "{'name': 'X', 'version': '19.0.1.0'}")
    return buf.getvalue()


class CodeRefused(Exception):
    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class Unreachable(Exception):
    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def sort_apps(modules, source, target):
    apps = []
    for name in sorted(modules):
        if name.startswith("x_"):
            apps.append(App(module=name, kind="other"))
        elif name == "web_responsive":
            apps.append(App(module=name, kind="oca", state="found", source="oca", version=target))
    return apps


def odoo_modules_not_analysed(modules, source, target):
    if "l10n_nl" not in modules:
        return []
    return [{"module": "l10n_nl", "hop": "16.0 to 17.0", "status": "not analysed", "note": ""}]


def from_zip(job_dir, app, data, target):
    with zipfile.ZipFile(io.BytesIO(data) if isinstance(data, bytes) else data) as zf:
        if f"{app.module}/__manifest__.py" not in zf.namelist():
            raise CodeRefused("module_missing", f"the zip has no {app.module} folder")
        zf.extractall(job_dir / "code" / app.module)  # <code>/<module>/<module>, as sources
    return replace(app, state="found", source="zip", version=target, detail="")


def from_github(job_dir, app, url, target):
    if not url.startswith("https://github.com/"):
        raise CodeRefused("not_github", "the link is not a GitHub repository")
    (job_dir / "code" / app.module / app.module).mkdir(parents=True, exist_ok=True)
    return replace(app, state="found", source=url, version=target, detail="")


class FetchFailed(Exception):
    def __init__(self, detail):
        super().__init__(f"oca_fetch_failed: {detail}")
        self.reason = "oca_fetch_failed"
        self.detail = detail


FETCHED: list[str] = []


def fetch(job_dir, app, target):
    """Like oca.fetch: the module's folder where the hops find it."""
    if app.module.startswith("broken_"):
        raise FetchFailed(f"PyPI has no wheel for {app.module}")
    (job_dir / "code" / app.module / app.module).mkdir(parents=True, exist_ok=True)
    FETCHED.append(app.module)
    return app


def leave_out(app):
    return replace(app, state="left_out", detail="")


def quality(runner, job_dir, hop_logs, enterprise=(), **_where):
    return [
        {"n": 7, "name": "Upgrade log without errors", "ok": bool(hop_logs), "detail": ""},
        {"n": 8, "name": "Every module installed", "ok": True, "detail": ""},
        {"n": 12, "name": "Production run replays the test", "ok": None, "detail": "not run"},
    ]


class AgentError(Exception):
    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class Agent:
    """Follows agent.Agent's contract: it spends on and talks into the job it is given."""

    COST = 0.25  # euros per propose or answer

    def __init__(self, cap_eur=25.0, propose_none=False, fix_in_chat=False):
        self.cap_eur = cap_eur
        self.propose_none = propose_none
        self.fix_in_chat = fix_in_chat
        self.seen: list[str] = []

    def _fix(self, job):
        return Fix(
            hop=job.hop,
            when="pre",
            kind="sql",
            body="ALTER TABLE res_partner ADD COLUMN IF NOT EXISTS x_old_ref varchar",
            why="Add the missing column back.",
        )

    def propose(self, job, tools):
        self.seen.append(tools.read_log(job.hop, 20))
        log_call(job, "read_log", {"hop": job.hop}, False)
        job.ai_cost_eur += self.COST
        if self.propose_none:
            job.chat.append({"role": "ai", "text": "I found nothing to fix."})
            return None
        job.chat.append({"role": "ai", "text": "Add the missing column back. Shall I?"})
        return self._fix(job)

    def answer(self, job, text, tools):
        sql = "SELECT count(*) FROM res_partner"
        rows = tools.query("work", sql)
        log_call(job, "query", {"sql": sql}, False)
        job.ai_cost_eur += self.COST
        job.chat.append({"role": "person", "text": text})
        reply = f"I looked at {len(rows)} row(s). {text}"
        fix = None
        if self.fix_in_chat:
            fix = self._fix(job)
            reply = fix.why + " Shall I?"
        job.chat.append({"role": "ai", "text": reply})
        return reply, fix


def install(monkeypatch):
    """Put the stand-ins where the pipeline and its run steps use them."""
    for name, attrs in {
        "modules": {
            "sort_apps": sort_apps,
            "odoo_modules_not_analysed": odoo_modules_not_analysed,
            "Unreachable": Unreachable,
        },
        "sources": {
            "from_zip": from_zip,
            "from_github": from_github,
            "leave_out": leave_out,
            "CodeRefused": CodeRefused,
        },
        "compare": {"quality": quality},
        "oca": {"fetch": fetch, "FetchFailed": FetchFailed},
    }.items():
        module = types.ModuleType(f"odoo_open_migrate.{name}")
        module.__dict__.update(attrs)
        for where in (pipeline_mod, runsteps_mod, resultsteps_mod):
            if hasattr(where, f"{name}_mod"):
                monkeypatch.setattr(where, f"{name}_mod", module)
