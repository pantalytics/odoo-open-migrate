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
from mcp.types import ToolAnnotations

from .. import __version__
from ..fixeffect import shown
from ..job import FULL, NO_ROOM, NoJob
from ..pipeline import MAX_BACKUP_BYTES, Pipeline, PipelineError
from . import fetch as fetch_mod
from . import gate
from .links import Links

LOCAL = TransportSecuritySettings(
    allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", "testserver"],
    allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
)
OPEN = TransportSecuritySettings(enable_dns_rebinding_protection=False)
MAX_BASE64 = 64 * 1024 * 1024  # characters of data_base64; larger goes by url

#: Every tool carries a title and its read/write hints (the Claude directory
#: requires them): reading, adding to a job, or destroying data.
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
ADD = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False)
#: migrate_upload fetches a public link the person gives: open to the world.
FETCH = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)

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
        except OSError as exc:
            if exc.errno not in FULL:
                raise
            raise ToolError(f"{NO_ROOM.reason}: {NO_ROOM.detail}") from None

    return call


def _owner() -> str:
    return gate.current.get().sub


def create_mcp(pipeline: Pipeline, links: Links | None = None, *, protected: bool):
    """The MCP server and its Starlette app (streamable HTTP, at /mcp).

    `links` makes the signed links; the routes that read them need the same one.
    """
    links = links or Links(pipeline)

    def mine(job: str) -> str:
        pipeline.mine(job, _owner())
        return job

    downloads = threading.BoundedSemaphore(MAX_DOWNLOADS)

    server = MCPServer(
        "odoo-open-migrate",
        version=__version__,
        instructions=(
            "Upgrade an Odoo backup zip one major version at a time. A job goes: "
            "migrate_upload_link (the backup is on the person's own computer: they send it "
            "themselves) or migrate_upload (it is at a public link), migrate_set_target, "
            "migrate_add_code (GitHub, or leave it out) or migrate_code_link (a zip) for each app "
            "that needs code, migrate_start. migrate_status "
            "shows where a job stands. After upload the backup is checked in the background "
            "(status says checking: true); while it is, migrate_start answers checking. "
            "On needs_fix: migrate_read_log and migrate_query show why, migrate_propose_fix "
            "offers a fix and migrate_approve_fix runs it once the person says yes; "
            "migrate_retry runs the same step again without a fix, when the cause has passed. "
            "On failed with retryable true: migrate_retry. On done: migrate_handover gives "
            "the program that builds a new server a link to the upgraded zip, as a test copy or "
            "to go live with. On needs_review the zips are there too, but a quality check "
            "failed: show the person `problems` before anything else."
        ),
    )

    @server.tool(title="Upload an Odoo backup to upgrade", annotations=FETCH)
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

    @server.tool(title="Make an upload link for a backup", annotations=ADD)
    @_guard
    def migrate_upload_link(filename: str = "") -> dict:
        """A link for a backup zip on the person's own computer. The person sends the file
        themselves, never through you: the result has `curl` and `page_url` for that, and
        `afterwards` says what happens next.

        `upload_url` takes one PUT, started within 15 minutes, and makes a job of theirs. It
        is a secret: whoever has it can upload as this person. filename: the zip's name.
        """
        return links.upload_link(_owner(), filename)

    @server.tool(title="See where an upgrade job stands", annotations=READ)
    @_guard
    def migrate_status(job: str) -> dict:
        """Where a job stands: state, hop, step, apps, error, the open fix proposal, and
        `problems`: the quality checks that failed (state needs_review)."""
        return pipeline.view(mine(job))

    @server.tool(title="Pick the target Odoo version", annotations=ADD)
    @_guard
    def migrate_set_target(job: str, target: str = "19.0", edition: str = "") -> dict:
        """Pick the target version (one major per hop). The edition stays the backup's."""
        pipeline.set_target(mine(job), target, edition or None)
        return pipeline.view(job)

    @server.tool(title="Point an app to its new code", annotations=ADD)
    @_guard
    def migrate_add_code(job: str, module: str, github: str = "", leave_out: bool = False) -> dict:
        """Point an app to its target-version code (GitHub URL, repo@branch) or leave it out.

        leave_out uninstalls the app and deletes its data, and that of every app that needs it:
        only after the person said so."""
        pipeline.add_code(mine(job), module, github=github or None, leave_out=leave_out)
        return pipeline.view(job)

    @server.tool(title="Make an upload link for an app's code", annotations=ADD)
    @_guard
    def migrate_code_link(job: str, module: str) -> dict:
        """A link for a zip with an app's target-version code, on the person's own computer. The
        person sends it themselves: the result has `curl` for that, and `afterwards`.

        `upload_url` takes one PUT, started within 15 minutes. It is a secret. For code on
        GitHub: migrate_add_code.
        """
        return links.code_link(_owner(), job, module)

    @server.tool(title="Reuse the answers of an earlier upgrade", annotations=ADD)
    @_guard
    def migrate_reuse(job: str, from_job: str) -> dict:
        """Answer a new backup of the same Odoo as a finished job was: its target, the apps left
        out, the code given and the approved fixes. An app that is new in the backup is asked.

        For the last run with today's data, after a test run (`from_job`) that went well.
        """
        pipeline.reuse(mine(job), mine(from_job), door="mcp", sub=_owner())
        return pipeline.view(job)

    @server.tool(title="Start the upgrade", annotations=ADD)
    @_guard
    def migrate_start(job: str, target: str = "") -> dict:
        """Start the upgrade once every app has code or is left out.

        target: the version you expect (for example 19.0); another is target_changed.
        While the backup is still checked after upload this answers checking;
        the job's status says when that is over.
        """
        pipeline.start(mine(job), target or None)
        return pipeline.view(job)

    @server.tool(title="Retry a failed upgrade", annotations=ADD)
    @_guard
    def migrate_retry(job: str) -> dict:
        """Try a job again (status says retryable): a failed one whose failure can pass, or
        one on needs_fix, which runs its step again from the snapshot without a new fix."""
        pipeline.retry(mine(job))
        return pipeline.view(job)

    @server.tool(title="Read an upgrade log", annotations=READ)
    @_guard
    def migrate_read_log(job: str, hop: str = "", lines: int = 200) -> str:
        """The last lines (at most 2000) of a hop's log ("17.0 to 18.0"; default: the hop
        the job is at). Quoted values are taken out line by line (customer data); names stay.
        """
        return pipeline.log_text(mine(job), hop or None, lines)

    @server.tool(title="Query the database being upgraded", annotations=READ)
    @_guard
    def migrate_query(job: str, sql: str, db: str = "work") -> list[dict]:
        """One read-only SELECT or WITH on the copy being upgraded (work) or the backup as
        restored (ref). At most 20 rows, each value cut at 200 characters; not while running.
        """
        return pipeline.query(mine(job), db, sql)

    @server.tool(title="Propose a fix for a stopped upgrade", annotations=ADD)
    @_guard
    def migrate_propose_fix(job: str, when: str, kind: str, body: str, why: str) -> dict:
        """Propose a fix for the hop the job stopped at. It runs only once the person approves it.

        when: pre | post. kind: sql (body is SQL), uninstall (body is a module),
        rename (body is "old new"), skip (body is one of our own steps, named
        "own step <name>" in the log, to leave it out for this job).
        why: one sentence for the person. The answer's `effect` says what the fix does to the
        data and `runs` is the exact text that runs: show both before you ask for a yes.
        """
        fix = pipeline.propose_fix(mine(job), when=when, kind=kind, body=body, why=why)
        return shown(fix)

    @server.tool(title="Approve and run a proposed fix", annotations=DESTRUCTIVE)
    @_guard
    def migrate_approve_fix(job: str, fix_id: str) -> dict:
        """Approve a proposed fix (only after the person said yes) and rerun its hop."""
        pipeline.approve(mine(job), fix_id, door="mcp", sub=_owner())
        return pipeline.view(job)

    @server.tool(title="Get the upgraded backup for the new server", annotations=READ)
    @_guard
    def migrate_handover(job: str, mode: str = "") -> dict:
        """A link to a finished job's upgraded zip, for the program that fills a new Odoo server.

        mode, always given: `test`, a test copy (mail, scheduled actions, payments and webhooks
        are off, with a banner on every page), or `live`, to go live with: as it was at the
        customer, and it starts sending. `starts` counts what will. Ask the person which one;
        never choose live for them.
        `url` works for 2 hours, more than once, without signing in. It is a secret: whoever
        has it can download the whole database. Pass it to that program only. For an
        Enterprise backup `left_behind.url` is the zip with what is not in the result: give
        that one to the person.
        """
        return links.handover(_owner(), job, mode)

    @server.tool(title="Delete an upgrade job", annotations=DESTRUCTIVE)
    @_guard
    def migrate_delete(job: str) -> dict:
        """Remove a job that is not running: its backup, copies, logs and result. For good."""
        pipeline.delete(mine(job))
        return {"job": job, "deleted": True}

    @server.tool(title="Report on an upgrade job", annotations=READ)
    @_guard
    def migrate_report(job: str) -> dict:
        """{job, state, error, report}: per hop its outcome and time, the quality checks
        once done, which tool calls changed the job and who approved which fix. For an
        Enterprise backup `report.community`: which open app takes over what, and what stayed
        behind."""
        return pipeline.report(mine(job))

    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=OPEN if protected else LOCAL,
    )
    return server, app
