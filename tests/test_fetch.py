import asyncio
import contextlib
import http.client
import io
import json
import socket
import threading

import pytest
from engine_fakes import Agent, backup_zip, install
from mcp.server.mcpserver.exceptions import ToolError

from odoo_open_migrate.job import JobStore, PipelineError
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server import fetch as fetch_mod
from odoo_open_migrate.server.mcp import create_mcp

PUBLIC = "93.184.215.14"


class Response:
    def __init__(self, status=200, body=b"", headers=None):
        self.status = status
        self.body = io.BytesIO(body)
        self.headers = headers or {}
        self.closed = False

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, n=-1):
        return self.body.read(n)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


class Net:
    """A pretend internet: host -> addresses, (host, target) -> response."""

    def __init__(self, hosts, pages):
        self.hosts = hosts
        self.pages = pages
        self.opened = []

    def resolve(self, host, port, type=0):
        if host not in self.hosts:
            raise socket.gaierror(-2, "Name or service not known")
        return [(socket.AF_INET, type, 6, "", (a, port)) for a in self.hosts[host]]

    def open(self, host, address, port, target):
        self.opened.append((host, address, port, target))
        page = self.pages[(host, target)]
        if isinstance(page, Exception):
            raise page
        return page


def get(net, url, max_bytes=10_000):
    return fetch_mod.fetch(url, max_bytes, resolve=net.resolve, open_=net.open)


def test_a_public_https_link_is_fetched_through_a_redirect():
    net = Net(
        {"files.example": [PUBLIC], "cdn.example": [PUBLIC]},
        {
            ("files.example", "/b/acme.zip?sig=1"): Response(
                302, headers={"Location": "https://cdn.example/x/acme%20db.zip"}
            ),
            ("cdn.example", "/x/acme%20db.zip"): Response(200, b"zip"),
        },
    )
    name, stream = get(net, "https://files.example/b/acme.zip?sig=1")
    assert (name, stream.read()) == ("acme db.zip", b"zip")
    # the connection goes to the address that was checked
    assert [o[:3] for o in net.opened] == [
        ("files.example", PUBLIC, 443),
        ("cdn.example", PUBLIC, 443),
    ]


NOT_PUBLIC = [
    "127.0.0.1",
    "10.0.0.5",
    "192.168.1.1",
    "169.254.169.254",
    "240.0.0.1",
    "0.0.0.0",
    "::1",
    "fe80::1",
    "::ffff:127.0.0.1",
    "fd00::1",
    "224.0.0.1",
    "64:ff9b::7f00:1",  # NAT64 of 127.0.0.1
    "64:ff9b::a9fe:a9fe",  # NAT64 of 169.254.169.254
    "64:ff9b:1::a00:5",  # local-use NAT64 of 10.0.0.5
]


@pytest.mark.parametrize("address", NOT_PUBLIC)
def test_a_host_that_is_not_public_is_refused(address):
    net = Net({"inside.example": [PUBLIC, address]}, {})
    with pytest.raises(PipelineError) as exc:
        get(net, "https://inside.example/b.zip")
    assert exc.value.reason == "bad_url"
    assert net.opened == []


def test_a_redirect_to_a_private_address_is_refused():
    net = Net(
        {"files.example": [PUBLIC], "meta.example": ["169.254.169.254"]},
        {("files.example", "/b.zip"): Response(301, headers={"Location": "https://meta.example/"})},
    )
    with pytest.raises(PipelineError) as exc:
        get(net, "https://files.example/b.zip")
    assert exc.value.reason == "bad_url"
    assert len(net.opened) == 1


@pytest.mark.parametrize(
    "url", ["http://files.example/b.zip", "file:///etc/passwd", "ftp://x/b.zip", "https:///b.zip"]
)
def test_only_https_links(url):
    with pytest.raises(PipelineError) as exc:
        get(Net({}, {}), url)
    assert exc.value.reason == "bad_url"


def test_more_than_three_redirects_fail():
    pages = {
        ("files.example", f"/{n}"): Response(302, headers={"Location": f"/{n + 1}"})
        for n in range(5)
    }
    net = Net({"files.example": [PUBLIC]}, pages)
    with pytest.raises(PipelineError) as exc:
        get(net, "https://files.example/0")
    assert exc.value.reason == "fetch_failed"
    assert len(net.opened) == 4


@pytest.mark.parametrize(
    "page",
    [
        http.client.RemoteDisconnected("closed"),
        TimeoutError("timed out"),
        ValueError("bad"),
        OSError("TLS failed"),
        Response(404),
        Response(302),
    ],
    ids=["disconnected", "timeout", "value", "os", "404", "redirect_nowhere"],
)
def test_every_other_failure_is_fetch_failed_with_a_sentence(page):
    net = Net({"files.example": [PUBLIC]}, {("files.example", "/b.zip"): page})
    with pytest.raises(PipelineError) as exc:
        get(net, "https://files.example/b.zip")
    assert exc.value.reason == "fetch_failed"
    assert exc.value.detail.endswith(".")


def test_an_unknown_host_is_fetch_failed():
    with pytest.raises(PipelineError) as exc:
        get(Net({}, {}), "https://nowhere.example/b.zip")
    assert exc.value.reason == "fetch_failed"


def test_a_zip_over_the_cap_is_refused_from_its_length():
    page = Response(200, b"", {"Content-Length": "10001"})
    net = Net({"files.example": [PUBLIC]}, {("files.example", "/b.zip"): page})
    with pytest.raises(PipelineError) as exc:
        get(net, "https://files.example/b.zip")
    assert (exc.value.reason, exc.value.status) == ("too_big", 413)
    assert page.closed


# The MCP tools ----------------------------------------------------------------


@pytest.fixture
def server(tmp_path, monkeypatch):
    install(monkeypatch)
    pipeline = Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(fail_hop="16.0 to 17.0"), Agent())
    server, _app = create_mcp(pipeline, protected=True)
    return server, pipeline


def call(server, name, **args):
    return asyncio.run(server.call_tool(name, args))


def text_of(result):
    assert not result.is_error, result
    return result.content[0].text


def test_mcp_upload_by_link_and_a_broken_download(server, monkeypatch):
    server, pipeline = server
    real = fetch_mod.fetch

    def fake_fetch(url, max_bytes):
        net = Net(
            {"files.example": [PUBLIC]},
            {("files.example", "/acme.zip"): Response(200, backup_zip())},
        )
        return real(url, max_bytes, resolve=net.resolve, open_=net.open)

    monkeypatch.setattr(fetch_mod, "fetch", fake_fetch)
    job = json.loads(text_of(call(server, "migrate_upload", url="https://files.example/acme.zip")))
    assert (job["state"], job["filename"]) == ("uploaded", "acme.zip")

    class Broken(Response):
        def read(self, n=-1):
            raise http.client.IncompleteRead(b"", 10)

    monkeypatch.setattr(fetch_mod, "fetch", lambda url, max_bytes: ("b.zip", Broken()))
    with pytest.raises(ToolError, match="fetch_failed: The download broke off"):
        call(server, "migrate_upload", url="https://files.example/b.zip")
    # no orphan for the broken one
    assert (
        len([p for p in pipeline.store.root.iterdir() if p.is_dir()]) == 1
    )  # no orphan for the broken one


def test_mcp_read_log_is_redacted(server):
    server, pipeline = server
    job = pipeline.upload("acme.zip", backup_zip())
    pipeline.set_target(job.id, "17.0")
    pipeline.add_code(job.id, "x_custom_quote", leave_out=True)
    pipeline.add_code(job.id, "x_theme", leave_out=True)
    pipeline.start(job.id)
    pipeline.wait(job.id)
    log = pipeline.read_log(job.id)
    with open(pipeline.store.get(job.id).report["hops"][-1]["log"], "a") as out:
        out.write("ERROR odoo.sql_db: value 'Jan Jansen, Dorpsstraat 1' too long\n")
    assert "Jansen" in pipeline.read_log(job.id) and log
    text = text_of(call(server, "migrate_read_log", job=job.id))
    assert "Jansen" not in text and "'?'" in text
    assert '"res_partner"' in text  # names stay


def test_nat64_of_a_public_address_is_public():
    assert fetch_mod.is_public("64:ff9b::5db8:d70e")  # 93.184.215.14


@pytest.mark.parametrize(
    "address", ["192.88.99.1", "::ffff:192.88.99.1", "2002:7f00:1::1", "2002:a00:1::", "fec0::1"]
)
def test_a_retired_range_is_not_public(address):
    assert not fetch_mod.is_public(address)


def test_a_download_past_the_deadline_is_fetch_failed(monkeypatch):
    net = Net({"files.example": [PUBLIC]}, {("files.example", "/b.zip"): Response(200, b"zip")})
    clock = iter([0.0, fetch_mod.DEADLINE - 1, fetch_mod.DEADLINE + 1])
    monkeypatch.setattr(fetch_mod.time, "monotonic", lambda: next(clock))
    _name, stream = get(net, "https://files.example/b.zip")
    assert stream.read(1) == b"z"
    with pytest.raises(PipelineError) as exc:
        stream.read(1)
    assert exc.value.reason == "fetch_failed" and "2 hours" in str(exc.value)


def test_mcp_url_downloads_two_at_a_time(server, monkeypatch):
    server, _pipeline = server
    gate_open, inside = threading.Event(), threading.Semaphore(0)
    answers = []

    def upload():
        with contextlib.suppress(ToolError):  # the empty zip is refused once it is in
            answers.append(call(server, "migrate_upload", url="https://x/a"))

    class Slow(Response):
        def read(self, n=-1):
            inside.release()
            gate_open.wait(10)
            return b""

    monkeypatch.setattr(fetch_mod, "fetch", lambda url, max_bytes: ("a.zip", Slow(200, b"")))
    threads = [threading.Thread(target=upload) for _ in range(2)]
    for t in threads:
        t.start()
    assert inside.acquire(timeout=5) and inside.acquire(timeout=5)
    with pytest.raises(ToolError, match="busy: "):
        call(server, "migrate_upload", url="https://x/c")
    gate_open.set()
    for t in threads:
        t.join(10)


def test_mcp_delete(server):
    server, pipeline = server
    job = pipeline.upload("acme.zip", backup_zip())
    assert json.loads(text_of(call(server, "migrate_delete", job=job.id)))["deleted"] is True
    assert not pipeline.job_dir(job.id).exists()
