"""Sign-in through OIDC against a pretend provider, bearer tokens, and who owns a job."""

import base64
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from engine_fakes import Agent, backup_zip, install
from fake_oidc import AUDIENCE, CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdP
from fastapi.testclient import TestClient

from odoo_open_migrate.job import JobStore
from odoo_open_migrate.pipeline import Pipeline
from odoo_open_migrate.runner.fake import FakeRunner
from odoo_open_migrate.server.api import create_app
from odoo_open_migrate.server.identity import OIDC, IdentityError, Settings, Signer, safe_next

BASE = "https://migrate.example.com"
ENV = {
    "OOM_OIDC_ISSUER": ISSUER,
    "OOM_OIDC_CLIENT_ID": CLIENT_ID,
    "OOM_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "OOM_SESSION_SECRET": "x" * 40,
    "OOM_BASE_URL": BASE,
    "OOM_OIDC_AUDIENCE": AUDIENCE,
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-06-18",
}


@pytest.fixture
def idp():
    return FakeIdP()


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    install(monkeypatch)
    return Pipeline(JobStore(tmp_path / "jobs"), FakeRunner(), Agent())


@pytest.fixture
def oidc(idp):
    return OIDC(Settings.from_env(ENV), http=idp.client()).discover()


@pytest.fixture
def client(pipeline, oidc):
    with TestClient(create_app(pipeline, oidc), base_url=BASE) as c:
        yield c


def sign_in(client, idp, next_path="/"):
    r = client.get("/auth/login", params={"next": next_path}, follow_redirects=False)
    assert r.status_code == 302
    at_idp = idp.client().get(r.headers["location"], follow_redirects=False)
    assert at_idp.status_code == 302
    return client.get(at_idp.headers["location"], follow_redirects=False)


def rpc(name, **arguments):
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def tool(client, token, name, **arguments):
    headers = MCP_HEADERS | {"Authorization": f"Bearer {token}"}
    r = client.post("/mcp", json=rpc(name, **arguments), headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["result"]


def upload(client, headers=None):
    files = {"file": ("acme.zip", backup_zip(), "application/zip")}
    r = client.post("/api/jobs", files=files, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()


# -- browser ---------------------------------------------------------------------------


def test_the_browser_signs_in_and_out(client, idp):
    r = client.get("/", follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, "/auth/login?next=/")
    assert client.get("/api/me").json()["reason"] == "unauthorized"

    r = client.get("/auth/login", follow_redirects=False)
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert r.headers["location"].startswith(f"{ISSUER}/authorize?")
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [f"{BASE}/auth/callback"]
    assert "oom_login=" in r.headers["set-cookie"] and "Path=/auth" in r.headers["set-cookie"]

    r = sign_in(client, idp)
    assert (r.status_code, r.headers["location"]) == (302, "/")
    cookie = next(v for v in r.headers.get_list("set-cookie") if v.startswith("oom_session="))
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Max-Age=28800", "Path=/"):
        assert part in cookie
    me = client.get("/api/me").json()
    assert me == {"mode": "oidc", "sub": "alice-sub", "email": "alice@example.com", "name": "Alice"}
    assert "Upgrade your Odoo" in client.get("/").text

    job = upload(client)
    assert job["owner"] == "alice-sub"

    r = client.post("/auth/logout", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith(f"{ISSUER}/end_session?client_id={CLIENT_ID}")
    assert client.get("/api/me").status_code == 401


def test_sign_in_goes_back_to_the_page_but_never_to_another_site(client, idp):
    assert sign_in(client, idp, "/?x=1").headers["location"] == "/?x=1"
    assert sign_in(client, idp, "//evil.example.org/").headers["location"] == "/"
    assert safe_next("https://evil.example.org") == "/"
    assert safe_next("/\\evil") == "/"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"nonce": "not-this-one"}, "bad_id_token"),
        ({"aud": "another-app"}, "bad_id_token"),
        ({"iss": "https://other.example.com"}, "bad_id_token"),
        ({"exp": 1000}, "bad_id_token"),
        ({"aud": [CLIENT_ID, "another-app"], "azp": "another-app"}, "bad_id_token"),
    ],
)
def test_an_id_token_that_does_not_check_out_is_refused(client, idp, changes, reason):
    idp.id_token_changes = changes
    r = sign_in(client, idp)
    assert r.status_code == 400
    assert f"({reason})" in r.text
    assert client.get("/api/me").status_code == 401


def test_an_id_token_signed_by_another_key_or_alg_is_refused(oidc, idp):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    good = idp.id_token("n")
    assert oidc.verify_id_token(good, "n")["sub"] == "alice-sub"
    idp.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    hmac_signed = jwt.encode(
        jwt.decode(good, options={"verify_signature": False}),
        "a-shared-secret-long-enough-for-hs256",
        algorithm="HS256",
        headers={"kid": idp.kid},
    )
    for token in (idp.id_token("n"), hmac_signed):
        with pytest.raises(IdentityError) as exc:
            oidc.verify_id_token(token, "n")
        assert exc.value.reason == "bad_id_token"


def test_callback_refusals_are_named(client, idp):
    r = client.get("/auth/callback", params={"code": "x", "state": "y"})
    assert (r.status_code, "(login_expired)" in r.text) == (400, True)
    login = client.get("/auth/login", follow_redirects=False)
    assert login.status_code == 302
    r = client.get("/auth/callback", params={"code": "x", "state": "wrong"})
    assert "(bad_state)" in r.text
    r = client.get("/auth/callback", params={"error": "access_denied"})
    assert "(idp_refused)" in r.text


def test_a_cookie_post_from_another_site_is_refused(client, idp):
    sign_in(client, idp)
    r = client.post("/api/jobs/abc/start", headers={"Origin": "https://evil.example.org"})
    assert (r.status_code, r.json()["reason"]) == (403, "bad_origin")
    r = client.post("/api/jobs/abc/start", headers={"Origin": BASE})
    assert r.json()["reason"] == "no_job"


# -- bearer tokens -----------------------------------------------------------------------


def test_bearer_tokens_on_api_and_mcp(client, idp):
    assert client.get("/api/health").json()["ok"] is True
    assert client.get("/version").json() == {"version": "0.1.0", "commit": None}
    meta = client.get("/.well-known/oauth-protected-resource").json()
    assert meta["authorization_servers"] == [ISSUER]

    r = client.post("/mcp", json=rpc("migrate_status", job="abc"), headers=MCP_HEADERS)
    assert r.status_code == 401
    assert "resource_metadata=" in r.headers["www-authenticate"]
    bad = {"Authorization": "Bearer not-active"}
    assert client.get("/api/me", headers=bad).json()["reason"] == "unauthorized"
    assert client.get("/api/me", headers={"Authorization": "Basic eA=="}).status_code == 401

    token = idp.grant("bob-sub", "bob@example.com")
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/me", headers=auth).json()["email"] == "bob@example.com"
    job = upload(client, auth)
    assert job["owner"] == "bob-sub"
    result = tool(client, token, "migrate_status", job=job["id"])
    assert json.loads(result["content"][0]["text"])["id"] == job["id"]

    data = base64.b64encode(backup_zip()).decode()
    result = tool(client, token, "migrate_upload", data_base64=data, filename="b.zip")
    mcp_job = json.loads(result["content"][0]["text"])
    assert mcp_job["owner"] == "bob-sub"
    listed = client.get("/api/jobs", headers=auth).json()["jobs"]
    assert {j["id"] for j in listed} == {job["id"], mcp_job["id"]}


def test_mcp_wants_a_bearer_token_not_the_session_cookie(client, idp):
    sign_in(client, idp)
    r = client.post("/mcp", json=rpc("migrate_status", job="abc"), headers=MCP_HEADERS)
    assert r.status_code == 401


def test_introspection_is_kept_a_minute(client, idp):
    auth = {"Authorization": f"Bearer {idp.grant('bob-sub', 'bob@example.com')}"}
    for _ in range(3):
        assert client.get("/api/me", headers=auth).status_code == 200
    assert idp.introspections == 1


def test_an_expired_or_foreign_token_is_not_active(oidc, idp):
    assert oidc.introspect(idp.grant("a", "a@example.com", exp=1000)) is None
    assert oidc.introspect(idp.grant("a", "a@example.com", iss="https://x.example.com")) is None
    assert oidc.introspect(idp.grant("a", "a@example.com", active="true")) is None
    picky = OIDC(Settings.from_env(ENV | {"OOM_OIDC_AUDIENCE": "migrate"}), http=idp.client())
    picky.discover()
    assert picky.introspect(idp.grant("a", "a@example.com", aud=["other"])) is None
    assert picky.introspect(idp.grant("a", "a@example.com", aud=["migrate"])).sub == "a"


# -- ownership ---------------------------------------------------------------------------


def test_another_persons_job_is_invisible(client, idp, pipeline):
    alice = {"Authorization": f"Bearer {idp.grant('alice-sub', 'alice@example.com')}"}
    bob_token = idp.grant("bob-sub", "bob@example.com")
    bob = {"Authorization": f"Bearer {bob_token}"}
    jid = upload(client, alice)["id"]

    nothing = client.get("/api/jobs/abc123", headers=bob)
    theirs = client.get(f"/api/jobs/{jid}", headers=bob)
    assert (theirs.status_code, theirs.json()["reason"]) == (nothing.status_code, "no_job")
    for method, path, body in [
        ("post", f"/api/jobs/{jid}/target", {"target": "19.0"}),
        ("post", f"/api/jobs/{jid}/start", None),
        ("post", f"/api/jobs/{jid}/chat", {"text": "hi"}),
        ("post", f"/api/jobs/{jid}/apps/x_theme", {"leave_out": True}),
        ("post", f"/api/jobs/{jid}/fixes/f1/approve", None),
        ("get", f"/api/jobs/{jid}/report", None),
        ("get", f"/api/jobs/{jid}/result", None),
    ]:
        r = getattr(client, method)(path, headers=bob, **({"json": body} if body else {}))
        assert r.json()["reason"] == "no_job", (path, r.text)
    assert client.get("/api/jobs", headers=bob).json() == {"jobs": []}
    for name, args in [
        ("migrate_status", {}),
        ("migrate_set_target", {"target": "19.0"}),
        ("migrate_start", {}),
        ("migrate_read_log", {}),
        ("migrate_report", {}),
    ]:
        result = tool(client, bob_token, name, job=jid, **args)
        assert result["isError"] and "no_job" in result["content"][0]["text"], name
    assert pipeline.store.get(jid).state == "uploaded"  # bob changed nothing
    assert client.get(f"/api/jobs/{jid}", headers=alice).json()["state"] == "uploaded"
    assert [j.id for j in pipeline.store.all("alice-sub")] == [jid]
    assert pipeline.store.all("bob-sub") == []


# -- settings and serve ------------------------------------------------------------------


def test_settings_come_whole_or_not_at_all():
    assert Settings.from_env({}) is None
    with pytest.raises(IdentityError) as exc:
        Settings.from_env({"OOM_OIDC_ISSUER": ISSUER})
    assert exc.value.reason == "oidc_incomplete" and "OOM_SESSION_SECRET" in exc.value.detail
    with pytest.raises(IdentityError) as exc:
        Settings.from_env(ENV | {"OOM_SESSION_SECRET": "short"})
    assert exc.value.reason == "weak_session_secret"
    with pytest.raises(IdentityError) as exc:
        Settings.from_env(ENV | {"OOM_BASE_URL": "http://migrate.example.com"})
    assert exc.value.reason == "not_https"
    local = Settings.from_env(ENV | {"OOM_BASE_URL": "http://127.0.0.1:8070"})
    assert local.secure_cookies is False


def test_discovery_must_name_the_configured_issuer(idp):
    settings = Settings.from_env(ENV | {"OOM_OIDC_ISSUER": "https://id.example.com/other"})
    with pytest.raises(IdentityError) as exc:
        OIDC(settings, http=idp.client()).discover()
    assert exc.value.reason == "oidc_discovery_failed"


def test_signed_cookies_cannot_be_changed():
    s = Signer("y" * 40, "session")
    value = s.dumps({"sub": "a"}, 60)
    assert s.loads(value)["sub"] == "a"
    _body, mac = value.split(".")
    forged = base64.urlsafe_b64encode(b'{"sub": "b", "exp": 9999999999}').rstrip(b"=").decode()
    assert s.loads(f"{forged}.{mac}") is None
    assert Signer("y" * 40, "login").loads(value) is None
    assert s.dumps({"sub": "a"}, -1) and s.loads(s.dumps({"sub": "a"}, -1)) is None


def test_serve_refuses_half_a_configuration(monkeypatch, capsys):
    from odoo_open_migrate.__main__ import main

    monkeypatch.setenv("OOM_OIDC_ISSUER", ISSUER)
    for name in ("OOM_OIDC_CLIENT_ID", "OOM_OIDC_CLIENT_SECRET", "OOM_SESSION_SECRET"):
        monkeypatch.delenv(name, raising=False)
    assert main(["serve", "--fake", "--host", "0.0.0.0"]) == 2
    assert "oidc_incomplete" in capsys.readouterr().err


def test_a_provider_that_does_not_answer_is_a_named_503(client, oidc, idp):
    oidc.config = oidc.config | {"introspection_endpoint": f"{ISSUER}/gone"}
    r = client.get("/api/me", headers={"Authorization": "Bearer whatever"})
    assert (r.status_code, r.json()["reason"]) == (503, "idp_unreachable")


# -- audience and organisations ----------------------------------------------------------

ORG = "urn:zitadel:iam:user:resourceowner:id"


def test_the_audience_is_required_with_oidc():
    env = {k: v for k, v in ENV.items() if k != "OOM_OIDC_AUDIENCE"}
    with pytest.raises(IdentityError) as exc:
        Settings.from_env(env)
    assert exc.value.reason == "oidc_incomplete" and "OOM_OIDC_AUDIENCE" in exc.value.detail


def test_a_token_without_the_audience_is_not_active(oidc, idp):
    assert oidc.introspect(idp.grant("a", "a@example.com", aud=[CLIENT_ID])) is None
    assert oidc.introspect(idp.grant("a", "a@example.com", aud=AUDIENCE)).sub == "a"


@pytest.fixture
def org_client(pipeline, idp):
    oidc = OIDC(Settings.from_env(ENV | {"OOM_OIDC_ALLOWED_ORGS": "org-1, org-2"}), idp.client())
    with TestClient(create_app(pipeline, oidc.discover()), base_url=BASE) as c:
        yield c


def test_a_bearer_from_another_organisation_is_not_allowed(org_client, idp):
    for extra, status in (({ORG: "org-2"}, 200), ({ORG: "org-9"}, 403), ({}, 403)):
        auth = {"Authorization": f"Bearer {idp.grant('bob-sub', 'b@example.com', **extra)}"}
        for _ in range(2):  # the cached answer is checked too
            r = org_client.get("/api/me", headers=auth)
            assert r.status_code == status, extra
        if status == 403:
            assert r.json()["reason"] == "not_allowed"
        r = org_client.post(
            "/mcp", json=rpc("migrate_status", job="abc"), headers=MCP_HEADERS | auth
        )
        assert r.status_code in ((200,) if status == 200 else (403,))


def test_login_checks_the_organisation_in_the_id_token_or_userinfo(org_client, idp):
    idp.id_token_changes = {ORG: "org-1"}
    assert sign_in(org_client, idp).status_code == 302
    assert org_client.get("/api/me").status_code == 200
    assert "urn:zitadel:iam:user:resourceowner" in idp.scopes[-1].split()

    org_client.cookies.clear()
    idp.id_token_changes, idp.userinfo_extra = {}, {ORG: "org-2"}
    assert sign_in(org_client, idp).status_code == 302

    org_client.cookies.clear()
    idp.userinfo_extra = {ORG: "org-7"}
    r = sign_in(org_client, idp)
    assert r.status_code == 403 and "not_allowed" in r.text
    assert org_client.get("/api/me").status_code == 401


def test_without_the_list_everyone_at_the_issuer_may_in(client, idp):
    auth = {"Authorization": f"Bearer {idp.grant('bob-sub', 'b@example.com', **{ORG: 'x'})}"}
    assert client.get("/api/me", headers=auth).status_code == 200
    r = client.get("/auth/login", follow_redirects=False)
    assert "resourceowner" not in r.headers["location"]
