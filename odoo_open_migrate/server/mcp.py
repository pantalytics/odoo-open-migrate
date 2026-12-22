"""The MCP server at /mcp: the same steps as the API, as tools (plan 3.5).

A member's own AI (through MCP Pro, or a self-hoster's client) does exactly
what the tool's screens and the built-in agent do: upload, pick the target,
point apps to their code, start, read the log, query read-only, propose a
fix and approve it. Every tool calls the `Pipeline`; a refusal comes back as
a tool error `<reason>: <sentence>`. A tool sees only the caller's own jobs
(`gate.current`); another person's job is `no_job`.
"""

import base64
import binascii
import functools
import threading

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from .. import __version__
from .. import consent as consent_mod
from ..job import NoJob
from ..pipeline import MAX_BACKUP_BYTES, Pipeline, PipelineError
from . import fetch as fetch_mod
from . import gate

LOCAL = TransportSecuritySettings(
    allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", "testserver"],
    allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
)
OPEN = TransportSecuritySettings(enable_dns_rebinding_protection=False)
MAX_BASE64 = 64 * 1024 * 1024  # characters of data_base64; larger goes by url
MAX_DOWNLOADS = 2  # url uploads at a time, on one worker, for everyone
BUSY = "The worker is already downloading two backups. Try again in a few minutes."


def _guard(fn):
    """Turn the pipeline's named refusals into tool errors."""

    @functools.wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except PipelineError as exc:
            raise ToolError(f"{exc.reason}: {exc.detail}") from None
        except NoJob as exc:
            raise ToolError(f"no_job: there is no job {exc.args[0]}") from None

    return call


def _owner() -> str:
    return gate.current.get().sub


def create_mcp(pipeline: Pipeline, *, protected: bool, base_url: str = ""):
    """The MCP server and its Starlette app (streamable HTTP, at /mcp).

    `base_url` is where the screens are: migrate_start's `consent_needed` gives the
    person's link there (consent.py)."""

    def mine(job: str) -> str:
        pipeline.mine(job, _owner())
        return job

    downloads = threading.BoundedSemaphore(MAX_DOWNLOADS)

    server = MCPServer(
        "odoo-open-migrate",
        version=__version__,
        instructions=(
            "Upgrade an Odoo backup zip one major version at a time. Order: migrate_upload, "
            "migrate_set_target, migrate_add_code for each app that needs code, migrate_start, "
            "then poll migrate_status. Before the first start the person confirms, once, on "
            "the job's screen that they have the right to upload the backup and are "
            "responsible for its contents; you cannot do that for them. After upload the "
            "backup is checked in the background (status says checking: true); "
            "migrate_start answers checking until that is done. When migrate_start "
            "says consent_needed, give the person the link it names and wait until they "
            "started it there. On needs_fix: migrate_read_log, migrate_query, "
            "migrate_propose_fix, and migrate_approve_fix once the person says yes. "
            "On failed with retryable true: migrate_retry."
        ),
    )

    @server.tool()
    @_guard
    def migrate_upload(url: str = "", data_base64: str = "", filename: str = "") -> dict:
        """Upload an Odoo backup zip: a public https link the worker can GET, or base64.

        base64 is for small zips only (64 MiB of text); send a larger one by url.
        """
        if bool(url) == bool(data_base64):
            raise PipelineError("one_source", "give url or data_base64, not both", 422)
        if url:
            if not downloads.acquire(blocking=False):
                raise PipelineError("busy", BUSY, 409)
            try:
                name, stream = fetch_mod.fetch(url, MAX_BACKUP_BYTES)
                with stream:
                    try:
                        job = pipeline.upload(filename or name, stream, _owner())
                    except fetch_mod.ERRORS as exc:
                        raise fetch_mod.failed(
                            f"The download broke off ({type(exc).__name__}: {exc})."
                        ) from None
            finally:
                downloads.release()
        else:
            if len(data_base64) > MAX_BASE64:
                raise PipelineError(
                    "too_big",
                    "data_base64 is larger than 64 MiB; give a url the worker can download",
                    413,
                )
            try:
                data = base64.b64decode(data_base64, validate=True)
            except (binascii.Error, ValueError):
                raise PipelineError("bad_base64", "data_base64 is not base64", 422) from None
            job = pipeline.upload(filename or "backup.zip", data, _owner())
        return pipeline.view(job.id)

    @server.tool()
    @_guard
    def migrate_status(job: str) -> dict:
        """Where a job stands: state, hop, step, apps, error, the open fix proposal."""
        return pipeline.view(mine(job))

    @server.tool()
    @_guard
    def migrate_set_target(job: str, target: str = "19.0", edition: str = "") -> dict:
        """Pick the target version (one major per hop). The edition stays the backup's."""
        pipeline.set_target(mine(job), target, edition or None)
        return pipeline.view(job)

    @server.tool()
    @_guard
    def migrate_add_code(job: str, module: str, github: str = "", leave_out: bool = False) -> dict:
        """Point an app to its target-version code (GitHub URL, repo@branch) or leave it out."""
        pipeline.add_code(mine(job), module, github=github or None, leave_out=leave_out)
        return pipeline.view(job)

    @server.tool()
    @_guard
    def migrate_start(job: str, target: str = "") -> dict:
        """Start the upgrade once every app has code or is left out.

        target: the version you expect (for example 19.0); another is target_changed.
        The first start needs the person's own yes on the job's screen (that they may
        upload this backup and answer for its contents). An AI cannot give it: without
        it this is consent_needed with the link to give the person. Once they ticked
        the box and pressed Start there, the job runs; poll migrate_status.
        """
        try:
            pipeline.start(mine(job), target or None, door="mcp", sub=_owner())
        except PipelineError as exc:
            if exc.reason != consent_mod.NEEDED:
                raise
            raise ToolError(f"{exc.reason}: {consent_mod.for_ai(base_url, job)}") from None
        return pipeline.view(job)

    @server.tool()
    @_guard
    def migrate_retry(job: str) -> dict:
        """Try a failed job again when its failure is retryable (status says retryable)."""
        pipeline.retry(mine(job))
        return pipeline.view(job)

    @server.tool()
    @_guard
    def migrate_read_log(job: str, hop: str = "", lines: int = 200) -> str:
        """The last lines (at most 2000) of a hop's log ("17.0 to 18.0"; default: the hop
        the job is at). Quoted values are taken out line by line (customer data); names stay.
        """
        return pipeline.log_text(mine(job), hop or None, lines)

    @server.tool()
    @_guard
    def migrate_query(job: str, sql: str, db: str = "work") -> list[dict]:
        """One read-only SELECT or WITH on the copy being upgraded (work) or the backup as
        restored (ref). At most 20 rows, each value cut at 200 characters; not while running.
        """
        return pipeline.query(mine(job), db, sql)

    @server.tool()
    @_guard
    def migrate_propose_fix(job: str, when: str, kind: str, body: str, why: str) -> dict:
        """Propose a fix for the hop the job stopped at. Runs only after migrate_approve_fix.

        when: pre | post. kind: sql (body is SQL), uninstall (body is a module),
        rename (body is "old new"). why: one sentence for the person.
        """
        fix = pipeline.propose_fix(mine(job), when=when, kind=kind, body=body, why=why)
        return fix.__dict__

    @server.tool()
    @_guard
    def migrate_approve_fix(job: str, fix_id: str) -> dict:
        """Approve a proposed fix (only after the person said yes) and rerun its hop."""
        pipeline.approve(mine(job), fix_id, door="mcp", sub=_owner())
        return pipeline.view(job)

    @server.tool()
    @_guard
    def migrate_delete(job: str) -> dict:
        """Remove a job that is not running: its backup, copies, logs and result. For good."""
        pipeline.delete(mine(job))
        return {"job": job, "deleted": True}

    @server.tool()
    @_guard
    def migrate_report(job: str) -> dict:
        """{job, state, error, report}: per hop its outcome and time, the quality checks
        once done, the AI's tool calls and who approved which fix."""
        return pipeline.report(mine(job))

    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=OPEN if protected else LOCAL,
    )
    return server, app
