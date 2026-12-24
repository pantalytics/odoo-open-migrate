"""The HTTP API under /api, the MCP server at /mcp and the tool's screens at /.

Who may in is `gate.py`: with OIDC (`identity.py`) or a shared password
(`password.py`) a session or a bearer token, without either local use only.
Every job route sees only the caller's own jobs: another person's job is
`no_job`, the same as one that is not there.

Errors are JSON `{"reason": "<fixed word>", "detail": "<sentence>"}` with a
4xx status.

The handlers that read a body are async for the body only: every pipeline
call runs in the thread pool, so a slow AI answer or a large upload never
holds up another request. The backup is written to the job's folder while
it arrives (`upload.py`), or, with an upload bucket, copied from the bucket
(`bucket_upload.py`).
"""

import contextlib
import functools
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from odoo_open_file_upload import Bucket
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..job import NoJob
from ..pipeline import MAX_BACKUP_BYTES, Pipeline, PipelineError, too_big
from ..resultsteps import TEST
from ..serveconf import SOURCE_URL
from ..sources import MAX_BYTES as CODE_MAX_BYTES
from . import bucket_upload, gate, links
from .mcp import create_mcp
from .upload import SLACK, content_length, receive_file

WEB = Path(__file__).parent / "web"


def error(status: int, reason: str, detail: str) -> JSONResponse:
    return JSONResponse({"reason": reason, "detail": detail}, status_code=status)


def code_too_big() -> PipelineError:
    return PipelineError(
        "too_big", "The zip is larger than 200 MB, the most we take for an app.", 413
    )


async def body_json(request: Request, *, empty_ok: bool = False) -> dict:
    if empty_ok and not await request.body():
        return {}
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise PipelineError("bad_json", "the body is not JSON", 422) from None
    if not isinstance(data, dict):
        raise PipelineError("bad_json", "the body is not a JSON object", 422)
    return data


def create_app(
    pipeline: Pipeline,
    signin: gate.SignIn | None = None,
    *,
    commit: str | None = None,
    support_url: str | None = None,
    source_url: str = SOURCE_URL,
    bucket: Bucket | None = None,
) -> FastAPI:
    """The worker's app: signed in through `signin` (OIDC, discovered, or a password), or
    local without it.

    `commit` is the git commit the image was built from, for `/version`;
    `support_url` where a person gets help, and `source_url` where this version's source is
    (AGPL-3.0, section 13), both for the screens (`/api/health`).
    `bucket` is where the browser uploads a backup (`bucket_upload.py`); without
    it the multipart upload at `POST /api/jobs` is the only way in.
    """
    signed = links.Links(pipeline, signin, bucket=bucket is not None)
    mcp_server, mcp_app = create_mcp(pipeline, signed, protected=signin is not None)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = pipeline.start_expiry()  # jobs past their days go, every hour
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            stop.set()

    app = FastAPI(title="odoo-open-migrate", version=__version__, lifespan=lifespan)
    app.state.pipeline = pipeline

    gate.install(app, signin)

    def mine(request: Request, job_id: str) -> str:
        pipeline.mine(job_id, gate.who(request).sub)
        return job_id

    @app.exception_handler(PipelineError)
    async def pipeline_error(_request: Request, exc: PipelineError):
        return error(exc.status, exc.reason, exc.detail)

    @app.exception_handler(NoJob)
    async def no_job(_request: Request, exc: NoJob):
        return error(404, "no_job", f"there is no job {exc.args[0]}")

    @app.exception_handler(RequestValidationError)
    async def bad_request(_request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ()))
        return error(422, "bad_request", f"{where}: {first.get('msg', 'invalid')}")

    def door(request: Request) -> str:
        """Who said yes, for the approvals: a bearer token is the API, else the screens."""
        return "api" if request.headers.get("authorization") else "screen"

    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "version": __version__,
            "docker": pipeline.docker_ok(),
            "ai": pipeline.agent is not None,
            "support_url": support_url,
            "source_url": source_url,
            "bucket": bucket is not None,
        }

    @app.get("/version")
    def version():
        return {"version": __version__, "commit": commit}

    @app.post("/api/jobs", status_code=201)
    async def upload(request: Request):
        owner = gate.who(request).sub
        length = content_length(request)
        if length is not None and length > MAX_BACKUP_BYTES + SLACK:
            raise too_big()
        # the multipart frame adds a little to the length: the cap is checked on the file itself
        hint = None if length is None else min(length, MAX_BACKUP_BYTES)
        job_id, path = await run_in_threadpool(pipeline.begin_upload, hint, owner)
        try:
            name = await receive_file(request, path, MAX_BACKUP_BYTES, too_big(), "the backup")
        except BaseException:
            await run_in_threadpool(pipeline.drop_upload, job_id)
            raise
        job = await run_in_threadpool(
            functools.partial(pipeline.finish_upload, job_id, name, owner, check_disk=True)
        )
        return await run_in_threadpool(pipeline.view, job.id)

    @app.get("/api/jobs")
    def jobs(request: Request):
        return {"jobs": [pipeline.view(j.id) for j in pipeline.store.all(gate.who(request).sub)]}

    @app.get("/api/jobs/{job_id}")
    def status(job_id: str, request: Request):
        return pipeline.view(mine(request, job_id))

    @app.delete("/api/jobs/{job_id}")
    def delete(job_id: str, request: Request):
        pipeline.delete(mine(request, job_id))
        return {"job": job_id, "deleted": True}

    @app.post("/api/jobs/{job_id}/target")
    async def target(job_id: str, request: Request):
        await run_in_threadpool(mine, request, job_id)
        data = await body_json(request)
        if not data.get("target"):
            raise PipelineError("no_target", "say the target version, for example 19.0", 422)
        await run_in_threadpool(
            pipeline.set_target, job_id, str(data["target"]), data.get("edition")
        )
        return await run_in_threadpool(pipeline.view, job_id)

    @app.post("/api/jobs/{job_id}/reuse")
    async def reuse(job_id: str, request: Request):
        await run_in_threadpool(mine, request, job_id)
        data = await body_json(request)
        earlier = await run_in_threadpool(mine, request, str(data.get("from_job") or ""))
        sub = gate.who(request).sub
        await run_in_threadpool(
            functools.partial(pipeline.reuse, job_id, earlier, door=door(request), sub=sub)
        )
        return await run_in_threadpool(pipeline.view, job_id)

    @app.post("/api/jobs/{job_id}/apps/{module}")
    async def add_code(job_id: str, module: str, request: Request):
        await run_in_threadpool(mine, request, job_id)
        kind = request.headers.get("content-type", "")
        if kind.startswith("multipart/"):
            length = content_length(request)
            if length is not None and length > CODE_MAX_BYTES + SLACK:
                raise code_too_big()
            path = await run_in_threadpool(pipeline.scratch, job_id)
            try:
                await receive_file(request, path, CODE_MAX_BYTES, code_too_big(), "the zip")
                await run_in_threadpool(add_zip, job_id, module, path)
            finally:
                await run_in_threadpool(path.unlink, missing_ok=True)
        else:
            data = await body_json(request)
            await run_in_threadpool(
                functools.partial(
                    pipeline.add_code,
                    job_id,
                    module,
                    github=data.get("github"),
                    leave_out=bool(data.get("leave_out")),
                )
            )
        return await run_in_threadpool(pipeline.view, job_id)

    def add_zip(job_id: str, module: str, path: Path) -> None:
        with path.open("rb") as fh:
            pipeline.add_code(job_id, module, zip_data=fh)

    @app.post("/api/jobs/{job_id}/start")
    async def start(job_id: str, request: Request):
        await run_in_threadpool(mine, request, job_id)
        data = await body_json(request, empty_ok=True)
        want = data.get("target")
        await run_in_threadpool(pipeline.start, job_id, str(want) if want else None)
        return await run_in_threadpool(pipeline.view, job_id)

    @app.post("/api/jobs/{job_id}/retry")
    def retry(job_id: str, request: Request):
        pipeline.retry(mine(request, job_id))
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/fixes/{fix_id}/approve")
    def approve(job_id: str, fix_id: str, request: Request):
        sub = gate.who(request).sub
        pipeline.approve(mine(request, job_id), fix_id, door=door(request), sub=sub)
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/fixes/{fix_id}/reject")
    def reject(job_id: str, fix_id: str, request: Request):
        pipeline.reject(mine(request, job_id), fix_id)
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/chat")
    async def chat(job_id: str, request: Request):
        await run_in_threadpool(mine, request, job_id)
        data = await body_json(request)
        answer = await run_in_threadpool(pipeline.chat, job_id, str(data.get("text", "")))
        return {"answer": answer, "job": await run_in_threadpool(pipeline.view, job_id)}

    @app.get("/api/jobs/{job_id}/report")
    def report(job_id: str, request: Request):
        return pipeline.report(mine(request, job_id))

    @app.get("/api/jobs/{job_id}/log")
    def log(job_id: str, request: Request, hop: str = "", lines: int = 200):
        text = pipeline.log_text(mine(request, job_id), hop or None, lines)
        return PlainTextResponse(text + "\n" if text else "")

    @app.get("/api/jobs/{job_id}/result")
    def result(job_id: str, request: Request, mode: str = TEST):
        job = pipeline.mine(job_id, gate.who(request).sub)
        path = pipeline.result(job_id, mode)
        return FileResponse(path, media_type="application/zip", filename=job.result_name(mode))

    @app.get("/api/jobs/{job_id}/left-behind")
    def left_behind(job_id: str, request: Request):
        job = pipeline.mine(job_id, gate.who(request).sub)
        path = pipeline.left_behind(job_id)
        return FileResponse(path, media_type="application/zip", filename=job.left_behind_name)

    links.install(app, pipeline, signed)
    bucket_upload.install(app, pipeline, bucket, signin)
    app.router.routes.extend(mcp_app.routes)
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
