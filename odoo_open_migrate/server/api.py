"""The HTTP API under /api, the MCP server at /mcp and the tool's screens at /.

Who may in is `gate.py`: with OIDC (`identity.py`) a session or a bearer
token, without it local use only. Every job route sees only the caller's own
jobs: another person's job is `no_job`, the same as one that is not there.

Errors are JSON `{"reason": "<fixed word>", "detail": "<sentence>"}` with a
4xx status.
"""

import contextlib
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..job import NoJob
from ..pipeline import Pipeline, PipelineError
from . import gate
from .identity import OIDC
from .mcp import create_mcp

WEB = Path(__file__).parent / "web"


def error(status: int, reason: str, detail: str) -> JSONResponse:
    return JSONResponse({"reason": reason, "detail": detail}, status_code=status)


async def body_json(request: Request) -> dict:
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise PipelineError("bad_json", "the body is not JSON", 422) from None
    if not isinstance(data, dict):
        raise PipelineError("bad_json", "the body is not a JSON object", 422)
    return data


def create_app(pipeline: Pipeline, oidc: OIDC | None = None) -> FastAPI:
    """The worker's app: signed in through `oidc` (discovered), or local without it."""
    mcp_server, mcp_app = create_mcp(pipeline, protected=oidc is not None)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp_server.session_manager.run():
            yield

    app = FastAPI(title="odoo-open-migrate", version=__version__, lifespan=lifespan)
    app.state.pipeline = pipeline

    gate.install(app, oidc)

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

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.post("/api/jobs", status_code=201)
    async def upload(request: Request):
        form = await request.form()
        file = form.get("file")
        if file is None or not hasattr(file, "file"):
            raise PipelineError("no_file", "send the backup as the multipart field file", 422)
        job = pipeline.upload(file.filename or "backup.zip", file.file, gate.who(request).sub)
        return pipeline.view(job.id)

    @app.get("/api/jobs")
    def jobs(request: Request):
        return {"jobs": [pipeline.view(j.id) for j in pipeline.store.all(gate.who(request).sub)]}

    @app.get("/api/jobs/{job_id}")
    def status(job_id: str, request: Request):
        return pipeline.view(mine(request, job_id))

    @app.post("/api/jobs/{job_id}/target")
    async def target(job_id: str, request: Request):
        mine(request, job_id)
        data = await body_json(request)
        if not data.get("target"):
            raise PipelineError("no_target", "say the target version, for example 19.0", 422)
        pipeline.set_target(job_id, str(data["target"]), data.get("edition"))
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/apps/{module}")
    async def add_code(job_id: str, module: str, request: Request):
        mine(request, job_id)
        kind = request.headers.get("content-type", "")
        if kind.startswith("multipart/"):
            form = await request.form()
            file = form.get("file")
            if file is None or not hasattr(file, "read"):
                raise PipelineError("no_file", "send the zip as the multipart field file", 422)
            pipeline.add_code(job_id, module, zip_data=await file.read())
        else:
            data = await body_json(request)
            pipeline.add_code(
                job_id, module, github=data.get("github"), leave_out=bool(data.get("leave_out"))
            )
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/start")
    def start(job_id: str, request: Request):
        pipeline.start(mine(request, job_id))
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/fixes/{fix_id}/approve")
    def approve(job_id: str, fix_id: str, request: Request):
        pipeline.approve(mine(request, job_id), fix_id)
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/fixes/{fix_id}/reject")
    def reject(job_id: str, fix_id: str, request: Request):
        pipeline.reject(mine(request, job_id), fix_id)
        return pipeline.view(job_id)

    @app.post("/api/jobs/{job_id}/chat")
    async def chat(job_id: str, request: Request):
        mine(request, job_id)
        data = await body_json(request)
        answer = pipeline.chat(job_id, str(data.get("text", "")))
        return {"answer": answer, "job": pipeline.view(job_id)}

    @app.get("/api/jobs/{job_id}/report")
    def report(job_id: str, request: Request):
        job = pipeline.mine(job_id, gate.who(request).sub)
        return {"job": job.id, "state": job.state, "error": pipeline.view(job_id)["error"]} | {
            "report": job.report
        }

    @app.get("/api/jobs/{job_id}/result")
    def result(job_id: str, request: Request):
        job = pipeline.mine(job_id, gate.who(request).sub)
        path = pipeline.result(job_id)
        stem = Path(job.filename).stem
        name = f"{stem}-odoo{job.target.split('.')[0]}.zip"
        return FileResponse(path, media_type="application/zip", filename=name)

    app.router.routes.extend(mcp_app.routes)
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
