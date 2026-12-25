"""Sign-in with one shared password: the settings, the sessions, the limit, the API token."""

import pytest
from engine_fakes import Agent, backup_zip, install
from fake_oidc import AUDIENCE, CLIENT_ID, CLIENT_SECRET, ISSUER
from fastapi.testclient import TestClient

from odoo_open_migrate.__main__ import main
from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.identity import IdentityError, safe_next
from odoo_open_migrate.server.password import (
    ALL_TRIES,
    ASSETS,
    TRIES,
    WEB,
    WINDOW,
    Password,
    PasswordSettings,
    TooManyTries,
    Tries,
)

BASE = "https://migrate.example.com"
RIGHT = "correct horse battery é"
TOKEN = "t0ken-" * 7
ENV = {"OOM_PASSWORD": RIGHT, "OOM_BASE_URL": BASE, "OOM_API_TOKEN": TOKEN}
OIDC_ENV = {
    "OOM_OIDC_ISSUER": ISSUER,
    "OOM_OIDC_CLIENT_ID": CLIENT_ID,
    "OOM_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "OOM_OIDC_AUDIENCE": AUDIENCE,
    "OOM_SESSION_SECRET": "x" * 40,
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-06-18",
}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())


def signin(**env) -> Password:
    return Password(PasswordSettings.from_env(ENV | env))


@pytest.fixture
def client(pipeline):
    with TestClient(create_app(pipeline, signin()), base_url=BASE) as c:
        yield c


def sign_in(client, password=RIGHT, next_path="/", **headers):
    return client.post(
        "/auth/login", json={"password": password, "next": next_path}, headers=headers
    )


# -- the settings ------------------------------------------------------------------------


def test_without_a_password_there_is_none():
    assert PasswordSettings.from_env({}) is None
    assert PasswordSettings.from_env({"OOM_PASSWORD": "", "OOM_BASE_URL": BASE}) is None
    assert PasswordSettings.from_env(OIDC_ENV) is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"OOM_PASSWORD": "short"}, "bad_password"),
        ({"OOM_PASSWORD": "x" * 11}, "bad_password"),
        ({"OOM_PASSWORD": "x" * 1025}, "bad_password"),
        ({"OOM_PASSWORD_FILE": "/some/file"}, "two_passwords"),
        ({"OOM_PASSWORD": "", "OOM_PASSWORD_FILE": "/not/there"}, "bad_password_file"),
        ({"OOM_PASSWORD": ""}, "password_incomplete"),  # a token alone
        ({"OOM_BASE_URL": ""}, "password_incomplete"),
        ({"OOM_BASE_URL": "http://migrate.example.com"}, "not_https"),
        ({"OOM_BASE_URL": "http://192.168.1.5:8070"}, "not_https"),
        ({"OOM_SESSION_SECRET": "short"}, "weak_session_secret"),
        ({"OOM_API_TOKEN": "short"}, "bad_api_token"),
        ({"OOM_API_TOKEN": "a b" * 20}, "bad_api_token"),
        ({"OOM_PASSWORD": TOKEN}, "bad_api_token"),
        (OIDC_ENV, "two_sign_ins"),
        ({"OOM_OIDC_CLIENT_ID": "left-over"}, "two_sign_ins"),
        (OIDC_ENV | {"OOM_PASSWORD": ""}, "two_sign_ins"),  # a token beside OIDC
    ],
)
def test_a_setting_that_does_not_fit_is_named_and_never_shown(changes, reason):
    with pytest.raises(IdentityError) as exc:
        PasswordSettings.from_env(ENV | changes)
    assert exc.value.reason == reason
    assert RIGHT not in str(exc.value) and TOKEN not in str(exc.value)


def test_the_password_from_a_file(tmp_path):
    file = tmp_path / "secret"
    file.write_text(RIGHT + "\n", encoding="utf-8")
    env = {"OOM_PASSWORD_FILE": str(file), "OOM_BASE_URL": BASE}
    settings = PasswordSettings.from_env(env)
    assert settings.password == RIGHT
    assert RIGHT not in repr(settings) and settings.session_secret not in repr(settings)
    file.write_text("\n")
    with pytest.raises(IdentityError) as exc:
        PasswordSettings.from_env(env)
    assert exc.value.reason == "bad_password"


# -- serve -------------------------------------------------------------------------------


@pytest.fixture
def serve(monkeypatch, tmp_path):
    import os

    import uvicorn

    for name in [n for n in os.environ if n.startswith("OOM_")]:
        monkeypatch.delenv(name)
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app))

    def run(env, host="0.0.0.0"):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        code = main(["serve", "--fake", "--host", host, "--jobs", str(tmp_path / "jobs")])
        return code, seen

    return run


def test_serve_beyond_localhost_wants_a_sign_in(serve, capsys):
    assert serve({})[0] == 2
    err = capsys.readouterr().err
    assert "Refused (no_token)" in err and "OOM_PASSWORD" in err and "OOM_OIDC_ISSUER" in err


@pytest.mark.parametrize("host", ["0.0.0.0", "127.0.0.1"])
def test_serve_with_a_password_wants_it_on_every_address(serve, host):
    code, seen = serve(ENV, host)
    assert code == 0
    assert TestClient(seen["app"], base_url=BASE).get("/api/jobs").status_code == 401


@pytest.mark.parametrize(
    ("env", "reason"),
    [({"OOM_PASSWORD": "short"}, "bad_password"), (ENV | OIDC_ENV, "two_sign_ins")],
)
def test_serve_refuses_before_it_listens(serve, capsys, env, reason):
    code, seen = serve(env)
    assert (code, seen) == (2, {})
    assert f"Refused ({reason})" in capsys.readouterr().err


# -- the browser -------------------------------------------------------------------------


def test_the_browser_signs_in_and_out(client, pipeline):
    r = client.get("/", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, "/auth/login?next=/")
    page = client.get("/auth/login?next=/")
    assert page.status_code == 200 and 'type="password"' in page.text
    assert page.headers["cache-control"] == "no-store"
    assert client.get("/api/jobs").json()["reason"] == "unauthorized"

    r = sign_in(client, Origin=BASE)
    assert (r.status_code, r.json()) == (200, {"next": "/"})
    cookie = r.headers["set-cookie"]
    for part in ("oom_session=", "HttpOnly", "Secure", "SameSite=lax", "Max-Age=28800", "Path=/"):
        assert part in cookie
    assert client.get("/api/me").json() == {
        "mode": "password", "sub": "local", "email": "", "name": "",
    }  # fmt: skip
    assert "Upgrade your Odoo" in client.get("/").text

    files = {"file": ("acme.zip", backup_zip(), "application/zip")}
    evil = client.post("/api/jobs", files=files, headers={"Origin": "https://evil.example.org"})
    assert (evil.status_code, evil.json()["reason"]) == (403, "bad_origin")
    job = client.post("/api/jobs", files=files, headers={"Origin": BASE}).json()
    assert job["owner"] == "local"

    r = client.post("/auth/logout", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, "/auth/login")
    assert client.get("/api/me").status_code == 401


def test_the_cookie_is_secure_only_on_https(pipeline):
    local = "http://localhost:8070"
    with TestClient(create_app(pipeline, signin(OOM_BASE_URL=local)), base_url=local) as c:
        assert "Secure" not in sign_in(c).headers["set-cookie"]
        assert c.get("/api/me").status_code == 200


def test_the_sign_in_page_has_its_files_and_no_other_is_open(client):
    page = client.get("/auth/login").text
    for path in ASSETS:
        assert client.get(path, follow_redirects=False).status_code == 200, path
    assert {p for p in ASSETS if p.strip("/") in page} == ASSETS  # nothing open for nothing
    for path in ("/app.js", "/screens.js", "/docs", "/openapi.json", "/fonts/", "//app.css"):
        assert client.get(path, follow_redirects=False).status_code == 302, path
    assert "fonts/murecho-latin.woff2" in (WEB / "app.css").read_text()


@pytest.mark.parametrize("wrong", ["", RIGHT[:-1], RIGHT + " ", RIGHT.upper(), "\ud800"])
def test_a_wrong_password_gets_no_session(client, wrong):
    body = '{"password": "\\ud800"}' if wrong == "\ud800" else None
    r = client.post("/auth/login", content=body) if body else sign_in(client, wrong)
    assert (r.status_code, r.json()["reason"]) == (401, "wrong_password")
    assert "set-cookie" not in r.headers


@pytest.mark.parametrize("origin", ["https://evil.example.org", "null", "http://localhost:8070"])
def test_a_sign_in_from_another_site_is_refused(client, origin):
    r = sign_in(client, Origin=origin)
    assert (r.status_code, r.json()["reason"]) == (403, "bad_origin")
    assert BASE in r.json()["detail"] and "set-cookie" not in r.headers


@pytest.mark.parametrize(
    "body",
    [b"", b"no json", b"[]", b'{"password": 1}', b"[" * 9000, b'{"password": "' + b"x" * 20000],
)
def test_a_body_that_is_not_a_sign_in(client, body):
    r = client.post("/auth/login", content=body)
    assert (r.status_code, r.json()["reason"]) == (422, "bad_request")


@pytest.mark.parametrize("path", ["//evil.example.org", "/\t/evil.example.org", "https://x.org", 7])
def test_after_the_sign_in_never_to_another_site(client, path):
    assert sign_in(client, next_path=path).json() == {"next": "/"}
    assert sign_in(client, next_path="/?x=1").json() == {"next": "/?x=1"}
    assert safe_next("/\n/evil") == "/"


def test_a_new_password_or_a_restart_ends_the_sessions():
    fixed = {"OOM_SESSION_SECRET": "s" * 40}
    first = signin(**fixed)
    cookie = first.session_cookie(first.session(first.sessions.dumps({"sub": "local"}, 60)))
    assert signin(**fixed).session(cookie).sub == "local"
    assert signin(**fixed, OOM_PASSWORD="another long password").session(cookie) is None
    assert signin().session(cookie) is None  # no secret set: random per process
    other = cookie[:-10] + ("a" if cookie[-10] != "a" else "b") + cookie[-9:]
    assert first.session(other) is None and first.session(None) is None


# -- the limit ---------------------------------------------------------------------------


def test_too_many_wrong_ones_stop_the_right_one_too(client):
    for _ in range(TRIES):
        assert sign_in(client, "not this one").status_code == 401
    r = sign_in(client)
    assert (r.status_code, r.json()["reason"]) == (429, "too_many_tries")
    assert 0 < int(r.headers["retry-after"]) <= WINDOW + 1
    assert r.json()["detail"].endswith("Try again in 15 minutes.")


def test_a_sign_in_from_another_site_does_not_use_up_the_tries(client):
    for _ in range(TRIES + 1):
        sign_in(client, "not this one", Origin="https://evil.example.org")
    assert sign_in(client).status_code == 200


def yes():
    return True


def no():
    return False


def test_the_limit_is_per_address_and_wears_off():
    now = [0.0]
    tries = Tries(lambda: now[0])
    for _ in range(TRIES):
        assert not tries.check("192.0.2.1", no)
    with pytest.raises(TooManyTries):
        tries.check("192.0.2.1", yes)
    assert tries.check("192.0.2.2", yes)
    now[0] = WINDOW
    assert tries.check("192.0.2.1", yes)
    for _ in range(TRIES - 1):
        tries.check("192.0.2.1", no)
    assert tries.check("192.0.2.1", yes)  # the right one clears the count
    assert not tries.wrong


def test_an_ipv6_network_is_one_address_and_everyone_together_has_a_limit():
    tries = Tries(lambda: 0.0)
    for n in range(TRIES):
        tries.check(f"2001:db8::{n}", no)
    with pytest.raises(TooManyTries):
        tries.check("2001:db8::ffff", yes)
    for n in range(ALL_TRIES - TRIES):
        tries.check(f"192.0.2.{n}", no)
    with pytest.raises(TooManyTries):
        tries.check("198.51.100.1", yes)
    assert len(tries.wrong) == ALL_TRIES


# -- the API and MCP ---------------------------------------------------------------------


def test_the_api_token_is_for_the_api_and_mcp(client):
    auth = {"Authorization": f"Bearer {TOKEN}"}
    evil = auth | {"Origin": "https://evil.example.org"}  # a bearer token is no cookie
    assert client.get("/api/me", headers=auth).json()["sub"] == "local"
    assert client.post("/api/jobs/none/start", headers=evil).json()["reason"] == "no_job"
    r = client.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS | auth)
    assert r.status_code == 200 and "migrate_status" in r.text


@pytest.mark.parametrize("token", [RIGHT.replace("é", "e"), "x" * 40, TOKEN[:-1]])
def test_no_other_bearer_gets_in(client, token):
    for r in (
        client.get("/api/me", headers={"Authorization": f"Bearer {token}"}),
        client.post(
            "/mcp", json=LIST_TOOLS, headers=MCP_HEADERS | {"Authorization": f"Bearer {token}"}
        ),
    ):
        assert (r.status_code, r.headers["www-authenticate"]) == (401, "Bearer")


def test_the_password_is_not_a_bearer_token_and_no_token_set_means_none(pipeline):
    app = create_app(pipeline, signin(OOM_PASSWORD="only-ascii-here", OOM_API_TOKEN=""))
    with TestClient(app, base_url=BASE) as c:
        for token in ("only-ascii-here", TOKEN):
            r = c.get("/api/me", headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 401
        sign_in(c, "only-ascii-here")
        assert c.post("/mcp", json=LIST_TOOLS, headers=MCP_HEADERS).status_code == 401
        assert c.get("/.well-known/oauth-protected-resource").status_code == 404
