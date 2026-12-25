"""Signed links: a backup in and a result out without a sign-in (API.md, "Signed links").

- `migrate_upload_link` makes a link for one `PUT` of a backup zip, for a
  file on the person's own computer. It is for that person, to be started
  within 15 minutes, and takes one upload: then it is `POST /api/jobs`.
- `migrate_code_link` makes the same for the zip with one app's code.
- `migrate_handover` and `POST /api/jobs/{id}/handover` make a link to one
  job's result zip, for the program that builds a server from it: `GET`
  only, 2 hours, as often as needed, gone with the job. The same kind of link
  goes with it for what is not in that zip: `left_behind`, and the code of an
  app the person gave as a zip (`codezip.py`).

The link is the whole permission, so each kind has its own key derived from
the session secret (`identity.Signer`; random per process in local mode): a
link of one kind, a session and a login never pass for one another. The
upload key also holds a random value per process, so a restart, which
forgets the used links, ends them all. Nothing in a link becomes a path: the
job is looked up by the id we signed, for the owner we signed.

`gate.py` leaves everything under `/api/links/` to this module.
"""

import functools
import re
import secrets
import shlex
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from .. import codezip
from ..backup import COMMUNITY
from ..expiry import delete_at
from ..job import App, Job, NoJob
from ..pipeline import MAX_BACKUP_BYTES, Pipeline, PipelineError, too_big
from ..resultsteps import check_mode, problems
from ..sources import MAX_BYTES as CODE_MAX_BYTES
from . import gate
from .identity import Signer
from .upload import content_length, receive_body

UPLOAD_SECONDS = 15 * 60
RESULT_SECONDS = 2 * 60 * 60
LEFT_BEHIND = "left_behind"  # what an Enterprise backup's result does not have
MAX_NAME = 200  # characters of a file name kept in a link
TOKEN = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

BAD_LINK = "This link is not valid or has expired. Ask for a new one."
USED = "This link was already used for an upload. Ask for a new one."
ONLY = "An upload link takes a PUT and a result link a GET, nothing else."
AFTERWARDS = (
    "The person sends the file themselves; it never goes through the AI. In a terminal, in the "
    "folder that holds the backup, run the curl line (on Windows: curl.exe): one upload, started "
    "within 15 minutes, at most 10 GiB. It answers with the job id. {proxy} Uploaded through the "
    "screen, the job id is in the browser's address after #job=. Then: migrate_status with the "
    "job id, and migrate_set_target."
)
PROXY = (
    "A proxy in front of this server may refuse a large file before it gets here; curl then shows "
    "413 or an error page instead of a job id. "
)
BY_SCREEN = (
    "For a large backup, or without a terminal, open page_url in a browser and sign in: that "
    "screen sends the file in parts straight to the storage, past that limit."
)
SAME_LIMIT = (
    "Without a terminal, open page_url in a browser and upload it there; the same limit goes for "
    "that screen."
)
NEXT = (
    "Tell your AI the job id: it follows the check with migrate_status and picks the version with "
    "migrate_set_target. Or go on in the browser."
)
CODE_AFTERWARDS = (
    "The person sends the zip themselves, one upload, started within 15 minutes, at most 200 MB: "
    "in a terminal, in the folder that holds it, with the curl line and the zip's own name (on "
    "Windows: curl.exe). It answers with the job's state. Then: migrate_status."
)
STOPPED = "This backup cannot be upgraded; the error says why."


def code_too_big() -> PipelineError:
    return PipelineError(
        "too_big", "The zip is larger than 200 MB, the most we take for an app.", 413
    )


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).replace(microsecond=0).isoformat()


def clean_name(filename: str) -> str:
    """The name alone, printable and not too long: for the job and the curl line."""
    name = "".join(c for c in Path(filename).name if c.isprintable())
    return name[-MAX_NAME:].strip() or "backup.zip"


class Links:
    """Makes and reads the two kinds of link."""

    def __init__(
        self, pipeline: Pipeline, signin: gate.SignIn | None = None, *, bucket: bool = False
    ):
        self.pipeline = pipeline
        self.bucket = bucket
        secret = signin.settings.session_secret if signin else secrets.token_urlsafe(32)
        self.uploads = Signer(secret, f"upload-link {secrets.token_urlsafe(32)}")
        self.results = Signer(secret, "result-link")
        self._used: dict[str, int] = {}  # an upload link's id -> when it expires
        self._guard = threading.Lock()

    # -- making them ---------------------------------------------------------------

    def upload_link(self, owner: str, filename: str = "") -> dict:
        self.pipeline.check_upload(owner)
        name = clean_name(filename)
        data = {"id": secrets.token_urlsafe(12), "sub": owner, "name": name}
        until = time.time() + UPLOAD_SECONDS
        url = f"{gate.base.get()}{gate.LINKS}upload/{self.uploads.dumps(data, UPLOAD_SECONDS)}"
        way = PROXY + (BY_SCREEN if self.bucket else SAME_LIMIT)
        return {
            "upload_url": url,
            "page_url": f"{gate.base.get()}/",
            "curl": f"curl --globoff -T {shlex.quote(name)} {url}",
            "expires_at": _iso(until),
            "afterwards": AFTERWARDS.format(proxy=way),
        }

    def code_link(self, owner: str, job_id: str, module: str) -> dict:
        """A link for one `PUT` of a zip with the code of one app of this job."""
        self.pipeline.takes_code(self.pipeline.mine(job_id, owner).id, module)
        data = {"id": secrets.token_urlsafe(12), "sub": owner, "job": job_id, "module": module}
        until = time.time() + UPLOAD_SECONDS
        url = f"{gate.base.get()}{gate.LINKS}upload/{self.uploads.dumps(data, UPLOAD_SECONDS)}"
        return {
            "upload_url": url,
            "curl": f"curl --globoff -T {module}.zip {url}",
            "expires_at": _iso(until),
            "afterwards": CODE_AFTERWARDS,
        }

    def handover(self, owner: str, job_id: str, mode: str | None = None) -> dict:
        """`mode` says which result: who builds a server decides whether it may send."""
        job = self.pipeline.mine(job_id, owner)
        mode = check_mode(mode)
        path = self.pipeline.result(job_id, mode)
        result = job.report["result"][mode]
        until = _iso(time.time() + RESULT_SECONDS)
        token = self.results.dumps({"sub": owner, "job": job.id, "mode": mode}, RESULT_SECONDS)
        community = job.report.get("community", {})
        left = community.get("left_behind")
        if left:
            data = {"sub": owner, "job": job.id, "file": LEFT_BEHIND}
            left = {
                "url": f"{gate.base.get()}{gate.LINKS}result/"
                f"{self.results.dumps(data, RESULT_SECONDS)}",
                "filename": job.left_behind_name,
                "size": left["size"],
            }
        return {
            "url": f"{gate.base.get()}{gate.LINKS}result/{token}",
            "filename": job.result_name(mode),
            "mode": mode,
            "starts": result.get("starts", {}),
            "problems": problems(job.report["checks"]),
            "size": path.stat().st_size,
            "sha256": result["sha256"],
            "version": job.target,
            "edition": COMMUNITY,
            "enterprise": self.pipeline.enterprise_modules(job),
            "apps": [self._app(owner, job, a) for a in job.apps if a.state == "found"]
            + [
                {
                    "module": m["name"],
                    "kind": "open",
                    "version": m["version"],
                    "source": f"{m['repo']}@{m['commit']}",
                }
                for m in community.get("installed", [])
            ],
            "python": community.get("python", []),
            "left_behind": left,
            "expires_at": min(until, delete_at(job), key=datetime.fromisoformat),
        }

    def _app(self, owner: str, job: Job, app: App) -> dict:
        """An app that is in the database; `code` is a link when its code came as a zip."""
        said = {k: getattr(app, k) for k in ("module", "kind", "version", "source")}
        if app.source == codezip.ZIP:
            path = codezip.pack(self.pipeline.job_dir(job.id), app.module)
            data = {"sub": owner, "job": job.id, "code": app.module}
            token = self.results.dumps(data, RESULT_SECONDS)
            url = f"{gate.base.get()}{gate.LINKS}result/{token}"
            said["code"] = {"url": url, **codezip.described(path)}
        return said

    # -- reading them --------------------------------------------------------------

    @staticmethod
    def _read(signer: Signer, token: str) -> dict:
        data = signer.loads(token) if TOKEN.fullmatch(token) else None
        if data is None:
            raise PipelineError("bad_link", BAD_LINK, 403)
        return data

    def open_result(self, token: str) -> tuple[str, Path]:
        """(the name the file leaves with, the file)."""
        data = self._read(self.results, token)
        job = self.pipeline.mine(data["job"], data["sub"])
        if data.get("file") == LEFT_BEHIND:
            return job.left_behind_name, self.pipeline.left_behind(job.id)
        if module := data.get("code"):
            path = codezip.pack(self.pipeline.job_dir(job.id), module)
            return path.name, path
        mode = check_mode(data.get("mode"))
        return job.result_name(mode), self.pipeline.result(job.id, mode)

    def begin(self, token: str, size: int | None) -> tuple[str, Path, dict]:
        """Use an upload link: a new job's folder, or a place in the job the code is for.
        Refused here, the link stays usable."""
        data = self._read(self.uploads, token)
        with self._guard:
            now = time.time()
            self._used = {k: exp for k, exp in self._used.items() if exp > now}
            if data["id"] in self._used:
                raise PipelineError("link_used", USED)
            if "module" in data:
                if size is not None and size > CODE_MAX_BYTES:
                    raise code_too_big()
                job_id = self.pipeline.mine(data["job"], data["sub"]).id
                self.pipeline.takes_code(job_id, data["module"])
                path = self.pipeline.scratch(job_id)
            else:
                job_id, path = self.pipeline.begin_upload(size, data["sub"])
            self._used[data["id"]] = data["exp"]
        return job_id, path, data

    def take_code(self, job_id: str, module: str, path: Path) -> dict:
        try:
            fh = path.open("rb")
        except FileNotFoundError:
            raise NoJob(job_id) from None  # removed while the zip came in
        with fh:
            self.pipeline.add_code(job_id, module, zip_data=fh)
        return self.pipeline.view(job_id)


class NoStore:
    """Every answer that a link gets, or that holds one, is kept by nobody (pure ASGI)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not (
            path.startswith(gate.LINKS) or path.endswith(("/handover", "/link"))
        ):
            return await self.app(scope, receive, send)

        async def private(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(PRIVATE)
            await send(message)

        return await self.app(scope, receive, private)


def install(app: FastAPI, pipeline: Pipeline, links: Links) -> None:
    """The handover route and the two links' own; call it before the screens are mounted."""
    app.add_middleware(NoStore)

    @app.post("/api/jobs/{job_id}/handover")
    def handover(job_id: str, request: Request, mode: str = ""):
        return links.handover(gate.who(request).sub, job_id, mode)

    @app.post("/api/jobs/{job_id}/apps/{module}/link")
    def code_link(job_id: str, module: str, request: Request):
        return links.code_link(gate.who(request).sub, job_id, module)

    @app.put(gate.LINKS + "upload/{token}", status_code=201)
    async def upload(token: str, request: Request):
        size = content_length(request)
        job_id, path, data = await run_in_threadpool(links.begin, token, size)
        if "module" in data:
            try:
                await receive_body(request, path, CODE_MAX_BYTES, code_too_big())
                view = await run_in_threadpool(links.take_code, job_id, data["module"], path)
            finally:
                await run_in_threadpool(path.unlink, missing_ok=True)
            return {"job": job_id, "module": data["module"], "state": view["state"]}
        try:
            await receive_body(request, path, MAX_BACKUP_BYTES, too_big())
        except BaseException:
            await run_in_threadpool(pipeline.drop_upload, job_id)
            raise
        job = await run_in_threadpool(
            functools.partial(
                pipeline.finish_upload, job_id, data["name"], data["sub"], check_disk=True
            )
        )
        view = await run_in_threadpool(pipeline.view, job.id)
        return {
            "job": job.id,
            "state": view["state"],
            "checking": view["checking"],
            "error": view["error"],
            "next": STOPPED if view["state"] == "failed" else NEXT,
        }

    @app.get(gate.LINKS + "result/{token}")
    def result(token: str):
        name, path = links.open_result(token)
        return FileResponse(path, media_type="application/zip", filename=name)

    @app.api_route(gate.LINKS + "{rest:path}", methods=METHODS, include_in_schema=False)
    def other(rest: str):
        return JSONResponse({"reason": "method_not_allowed", "detail": ONLY}, status_code=405)
