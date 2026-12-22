"""A file sent as multipart, or as the body itself, written to the job's folder as it arrives.

Starlette's own form parser spools a file to the system's temporary folder
first; a 10 GiB backup would sit there whole before the job saw a byte. This
reads the request body as it comes, writes the one file field straight to
where the pipeline wants it, and stops at the size cap as soon as it is
passed. Disk writes run in the thread pool, so the server keeps answering.
"""

from pathlib import Path

from python_multipart.multipart import MultipartParser, MultipartState, parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request

from ..job import PipelineError

FLUSH = 1 << 20  # write to disk in pieces of about 1 MiB
SLACK = 1 << 20  # what the multipart frame may add to a Content-Length
MAX_HEADER_COUNT = 8  # headers in one part; a browser sends two or three
MAX_HEADER_SIZE = 4096  # bytes in one part's header line
BROKE_OFF = "the upload broke off before the end; send it again"


def content_length(request: Request) -> int | None:
    value = request.headers.get("content-length", "")
    return int(value) if value.isdigit() else None


def no_file(what: str) -> PipelineError:
    return PipelineError("no_file", f"send {what} as the multipart field file", 422)


async def receive_body(request: Request, dest: Path, cap: int, too_big: PipelineError) -> None:
    """Write the request body itself to `dest` (a PUT, `curl -T`).

    The bytes are counted as they come, so a chunked body meets the cap too:
    more than `cap` raises `too_big` (the caller removes `dest`).
    """
    size, buf = 0, bytearray()
    out = await run_in_threadpool(dest.open, "wb")
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                raise too_big
            buf.extend(chunk)
            if len(buf) >= FLUSH:
                await run_in_threadpool(out.write, bytes(buf))
                buf.clear()
        if buf:
            await run_in_threadpool(out.write, bytes(buf))
    except ClientDisconnect:
        raise PipelineError("bad_request", BROKE_OFF, 422) from None
    finally:
        await run_in_threadpool(out.close)


async def receive_file(
    request: Request, dest: Path, cap: int, too_big: PipelineError, what: str
) -> str:
    """Write the multipart field `file` to `dest`; return the file's name as sent.

    More than `cap` bytes raises `too_big` (the caller removes `dest`).
    """
    kind, params = parse_options_header(request.headers.get("content-type", ""))
    if kind != b"multipart/form-data" or not params.get(b"boundary"):
        raise no_file(what)
    state = {"field": b"", "value": b"", "headers": {}, "in_file": False, "found": False}
    meta = {"name": "", "size": 0, "over": False, "file_ended": False}
    buf = bytearray()

    def on_part_begin() -> None:
        state["headers"], state["in_file"] = {}, False

    def on_header_field(data: bytes, start: int, end: int) -> None:
        state["field"] += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        state["value"] += data[start:end]

    def on_header_end() -> None:
        state["headers"][state["field"].lower()] = state["value"]
        state["field"], state["value"] = b"", b""

    def on_headers_finished() -> None:
        _, opts = parse_options_header(state["headers"].get(b"content-disposition", b""))
        if opts.get(b"name") == b"file" and not state["found"]:
            state["in_file"] = state["found"] = True
            meta["name"] = opts.get(b"filename", b"").decode("utf-8", "replace")

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if not state["in_file"] or meta["over"]:
            return
        meta["size"] += end - start
        if meta["size"] > cap:
            meta["over"] = True
            return
        buf.extend(data[start:end])

    def on_part_end() -> None:
        if state["in_file"]:
            meta["file_ended"] = True
        state["in_file"] = False

    parser = MultipartParser(
        params[b"boundary"],
        {
            "on_part_begin": on_part_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished,
            "on_part_data": on_part_data,
            "on_part_end": on_part_end,
        },
        max_header_count=MAX_HEADER_COUNT,
        max_header_size=MAX_HEADER_SIZE,
    )
    broken = PipelineError("bad_request", "the multipart body is broken", 422)
    out = await run_in_threadpool(dest.open, "wb")
    try:
        async for chunk in request.stream():
            try:
                parser.write(chunk)
            except Exception:
                raise broken from None
            if meta["over"]:
                raise too_big
            if len(buf) >= FLUSH:
                await run_in_threadpool(out.write, bytes(buf))
                buf.clear()
        try:
            parser.finalize()
        except Exception:
            raise broken from None
        if parser.state != MultipartState.END or (state["found"] and not meta["file_ended"]):
            # The closing delimiter never came: a dropped connection, not a smaller file.
            raise PipelineError("bad_request", BROKE_OFF, 422)
        if buf:
            await run_in_threadpool(out.write, bytes(buf))
    finally:
        await run_in_threadpool(out.close)
    if not state["found"]:
        raise no_file(what)
    return meta["name"]
