"""Backups uploaded by the browser straight into an S3 bucket (odoo-open-file-upload).

With `OOM_UPLOAD_S3_*` set (serveconf.py), the browser asks for a token,
uploads the zip to the bucket with presigned URLs (the library's signer
routes, under `/api` so the gate applies), and then names the object here.
The object is copied into the job's folder and deleted from the bucket,
whatever the outcome. Without the settings these routes answer `no_bucket`
and the multipart upload at `POST /api/jobs` is the way in, as before.

- `POST /api/uploads`: a token for the caller: `{token, endpoint, max_bytes}`;
  refused (`too_many_jobs`) when they could not make a job anyway.
- `POST /api/uploads/check` with `{size}`: the size, disk and open-jobs checks
  of a file just chosen, before a byte of it is sent.
- `{endpoint}/put`, `/create`, `/part`, `/list`, `/complete`, `/abort`: the
  library's signer.
- `POST /api/jobs/from-upload` with `{token, key, name}`: the job, as
  `POST /api/jobs` answers it.

Every token of one person has the same key prefix, `jobs/<16 hex of
sha256(sub)>/`, so the signer's budget (`max_total_bytes`, 10 GiB) counts all
they have in the bucket, not one token's share.

The token is signed with a secret derived from `OOM_SESSION_SECRET`, so any
instance with the same settings verifies it; in local mode it is random per
process.
"""

import hashlib
import hmac
import json
import logging
import re
import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from odoo_open_file_upload import Bucket, BucketError, Signer, SignRefused, TokenRefused, issue
from odoo_open_file_upload.starlette import routes, static
from starlette.concurrency import run_in_threadpool

from ..pipeline import MAX_BACKUP_BYTES, Pipeline, PipelineError, too_big
from . import gate
from .identity import OIDC

log = logging.getLogger(__name__)

TOKEN_LABEL = b"oom-upload-token"
TOKEN_SECONDS = 24 * 3600
ENDPOINT = "/api/uploads/{token}/s3"
ASSETS = "/uploads/assets"
RETRIES = 3  # a broken connection while copying: go on from the offset at most this often
NOT_SET = "OOM_UPLOAD_S3_* not set: uploads come in as multipart, as before"
NO_BUCKET = "This server takes uploads at POST /api/jobs; it has no upload bucket."
NO_UPLOAD = "There is no such upload. Upload the backup again."
REFUSED = "This upload cannot be used. Upload the backup again."
UNREACHABLE = "The upload storage did not answer. Try again in a minute."
INCOMPLETE = "The backup did not arrive whole from the upload storage. Upload it again."
TOKEN_IN_PATH = re.compile(r"(/api/uploads/)[^/?#\s]+(/s3)|(/api/links/\w+/)[^/?#\s]+")


def owner_prefix(sub: str) -> str:
    """The one key prefix of all of a person's uploads; no random part, so the cap is theirs."""
    return f"jobs/{hashlib.sha256(sub.encode()).hexdigest()[:16]}/"


class HideUploadTokens(logging.Filter):
    """An access log line shows `/api/uploads/<token>/s3/...` or `/api/links/upload/<token>`
    (links.py), never the token itself."""

    def filter(self, record: logging.LogRecord) -> bool:
        def hide(value):
            if not isinstance(value, str):
                return value
            return TOKEN_IN_PATH.sub(lambda m: f"{m[1] or m[3]}<token>{m[2] or ''}", value)

        record.msg = hide(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(hide(a) for a in record.args)
        return True


def hide_tokens_in_access_log() -> None:
    """Put `HideUploadTokens` on uvicorn's access logger, once; uvicorn keeps it."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, HideUploadTokens) for f in access.filters):
        access.addFilter(HideUploadTokens())


def startup_line(bucket: Bucket | None) -> str:
    """The one line `serve` prints about where uploads go. Never a key."""
    return f"uploads go through the bucket {bucket.bucket}" if bucket else NOT_SET


def token_secret(oidc: OIDC | None) -> bytes:
    """HMAC-SHA256 of the session secret with a label of its own; random in local mode."""
    if oidc is None:
        return secrets.token_bytes(32)
    key = oidc.settings.session_secret.encode()
    return hmac.new(key, TOKEN_LABEL, hashlib.sha256).digest()


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise PipelineError("bad_json", "the body is not JSON", 422) from None
    if not isinstance(data, dict):
        raise PipelineError("bad_json", "the body is not a JSON object", 422)
    return data


def _fields(data: dict, *names: str) -> list[str]:
    values = [data.get(n) for n in names]
    for name, value in zip(names, values, strict=True):
        if not isinstance(value, str) or not value.strip():
            raise PipelineError("bad_request", f"{name}: give it as a string", 422)
    return [v.strip() for v in values]


def copy_object(bucket: Bucket, key: str, path: Path, size: int) -> None:
    """Stream the object into `path`, the cap checked per chunk, resumed after a break.

    A break is a connection that fails or a stream that ends before `size`;
    either way the copy goes on from what was written, at most `RETRIES` times.
    """
    written, breaks = 0, 0
    with path.open("wb") as out:
        while written < size:
            try:
                for chunk in bucket.open_stream(key, start=written):
                    written += len(chunk)
                    if written > MAX_BACKUP_BYTES or written > size:
                        raise too_big()
                    out.write(chunk)
            except BucketError as exc:
                if exc.reason != "unreachable" or breaks >= RETRIES:
                    raise
            else:
                if written < size and breaks >= RETRIES:
                    raise PipelineError("bucket_unreachable", INCOMPLETE, 502)
            breaks += 1


def _refusal(exc: Exception) -> PipelineError:
    """The library's refusal as migrate's fixed word; no bucket detail for the browser."""
    if isinstance(exc, TokenRefused):
        return PipelineError("upload_refused", REFUSED, 401)
    if isinstance(exc, SignRefused):
        if exc.reason in ("too_large", "over_budget"):
            return too_big()
        return PipelineError("upload_refused", REFUSED, 403)
    if isinstance(exc, BucketError) and exc.reason == "not_found":
        return PipelineError("no_upload", NO_UPLOAD, 404)
    return PipelineError("bucket_unreachable", UNREACHABLE, 502)


def install(
    app: FastAPI, pipeline: Pipeline, bucket: Bucket | None, oidc: OIDC | None
) -> Signer | None:
    """The upload routes; call it before the `/` screens are mounted."""

    if bucket is None:

        @app.post("/api/uploads")
        @app.post("/api/uploads/check")
        @app.post("/api/jobs/from-upload")
        def no_bucket():
            raise PipelineError("no_bucket", NO_BUCKET, 404)

        return None

    secret = token_secret(oidc)
    signer = Signer(bucket, secret, max_file_bytes=MAX_BACKUP_BYTES)

    @app.post("/api/uploads")
    def new_upload(request: Request):
        owner = gate.who(request).sub
        pipeline.check_upload(owner)
        token = issue(
            secret,
            owner=owner,
            prefix=owner_prefix(owner),
            max_total_bytes=MAX_BACKUP_BYTES,
            ttl=TOKEN_SECONDS,
        )
        endpoint = ENDPOINT.replace("{token}", token)
        return {"token": token, "endpoint": endpoint, "max_bytes": MAX_BACKUP_BYTES}

    @app.post("/api/uploads/check")
    async def check_file(request: Request):
        size = (await _body(request)).get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise PipelineError("bad_request", "size: give it as a whole number of bytes", 422)
        await run_in_threadpool(pipeline.check_upload, gate.who(request).sub, size)
        return {"ok": True}

    @app.post("/api/jobs/from-upload", status_code=201)
    async def from_upload(request: Request):
        token, key, name = _fields(await _body(request), "token", "key", "name")
        owner = gate.who(request).sub
        try:
            grant = signer.grant(token)
        except TokenRefused as exc:
            raise _refusal(exc) from None
        # Another person's upload is not there for this caller, and neither is a key
        # outside the token's prefix: nothing is read or deleted for them.
        if grant.owner != owner:
            raise PipelineError("no_upload", NO_UPLOAD, 404)
        if not grant.owns(key):
            raise PipelineError("upload_refused", REFUSED, 403)
        try:
            return await run_in_threadpool(take, token, key, name, owner)
        finally:
            await run_in_threadpool(forget, key)

    def take(token: str, key: str, name: str, owner: str) -> dict:
        try:
            size = signer.check(token, key)
        except (TokenRefused, SignRefused, BucketError) as exc:
            raise _refusal(exc) from None
        job_id, path = pipeline.begin_upload(size, owner)
        try:
            copy_object(bucket, key, path, size)
        except BucketError as exc:
            pipeline.drop_upload(job_id)
            raise _refusal(exc) from None
        except BaseException:
            pipeline.drop_upload(job_id)
            raise
        job = pipeline.finish_upload(job_id, name, owner, check_disk=True)
        return pipeline.view(job.id)

    def forget(key: str) -> None:
        # Copied, refused or failed: the object goes. The bucket's lifecycle rule is the
        # net behind a delete that does not get through.
        try:
            bucket.delete(key)
        except BucketError as exc:
            log.warning("an upload was not deleted from the bucket (%s)", exc.reason)

    app.router.routes.extend([*routes(signer, base=ENDPOINT), static(ASSETS)])
    return signer
