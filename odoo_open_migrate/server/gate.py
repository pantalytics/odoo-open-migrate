"""The door: who may in, chosen once at startup (no fallbacks).

- **OIDC** (`identity.OIDC` given): `/` and `/api` want a session (the
  browser) or a bearer token, `/mcp` a bearer token; `/api/health`, `/version`, the
  `/auth/*` routes and the protected-resource metadata are open, and so is
  `/api/links/`, where the signed link is the permission (`links.py`). A browser
  without a session is sent to `/auth/login`.
- **Password** (`password.Password` given): the same door for a self-hoster
  without a provider: the session comes from one shared password, the bearer
  token is `OOM_API_TOKEN`, and the sign-in page's own files are open too.
- **Local** (neither): no sign-in, every request is `identity.LOCAL`. `serve`
  only listens on loopback then (`no_token`).

The principal goes on `request.state.principal` and in `current` (for the
MCP tools, which have no request of their own).
"""

import contextvars
import html
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import password
from .identity import LOCAL, LOGIN_SECONDS, OIDC, SESSION_SECONDS, IdentityError, Principal

SignIn = OIDC | password.Password

SESSION_COOKIE = "oom_session"
LOGIN_COOKIE = "oom_login"
OPEN = ("/api/health", "/version", "/.well-known/oauth-protected-resource")
LINKS = "/api/links/"  # every path under it is answered by links.py
SAFE = ("GET", "HEAD", "OPTIONS")

current: contextvars.ContextVar[Principal] = contextvars.ContextVar("principal", default=LOCAL)
# Where this server is reached, for the links it hands out: OOM_BASE_URL, or in local
# mode the address the request came to.
base: contextvars.ContextVar[str] = contextvars.ContextVar("base")


def who(request: Request) -> Principal:
    return request.state.principal


def _error(status: int, reason: str, detail: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"reason": reason, "detail": detail}, status_code=status, headers=headers)


def install(app: FastAPI, signin: SignIn | None) -> None:
    """The middleware and, with a sign-in, the `/auth` routes."""
    shared = isinstance(signin, password.Password)
    mode = "local" if signin is None else "password" if shared else "oidc"

    @app.get("/api/me")
    def me(request: Request):
        p = who(request)
        return {"mode": mode, "sub": p.sub, "email": p.email, "name": p.name}

    if signin is None:

        @app.middleware("http")
        async def local(request: Request, call_next):
            request.state.principal = LOCAL
            current.set(LOCAL)
            base.set(str(request.base_url).rstrip("/"))
            return await call_next(request)

        return

    settings = signin.settings
    resource_meta = f"{settings.base}/.well-known/oauth-protected-resource"
    challenge = {
        "WWW-Authenticate": "Bearer" if shared else f'Bearer resource_metadata="{resource_meta}"'
    }
    open_paths = {*OPEN, *(password.ASSETS if shared else ())}

    async def bearer(request: Request) -> Principal | Response | None:
        header = request.headers.get("authorization", "")
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return _error(401, "unauthorized", "Send a bearer token.", challenge)
        try:
            found = await run_in_threadpool(signin.introspect, token.strip())
        except IdentityError as exc:
            return _error(exc.status, exc.reason, exc.detail)
        if found is None:
            return _error(401, "unauthorized", "The token is not active.", challenge)
        return found

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if path in open_paths or path.startswith(("/auth/", LINKS)):
            request.state.principal = LOCAL
            return await call_next(request)
        is_api, is_mcp = path.startswith("/api"), path.startswith("/mcp")
        found = await bearer(request) if (is_api or is_mcp) else None
        if isinstance(found, Response):
            return found
        if found is None and not is_mcp:
            found = signin.session(request.cookies.get(SESSION_COOKIE))
            origin = request.headers.get("origin")
            if found and request.method not in SAFE and origin and origin != settings.origin:
                return _error(403, "bad_origin", "This request did not come from this site.")
        if found is None:
            if is_api or is_mcp:
                return _error(401, "unauthorized", "Sign in, or send a bearer token.", challenge)
            if request.method not in SAFE:
                return _error(401, "unauthorized", "Sign in first.")
            return RedirectResponse(f"/auth/login?next={quote(path, safe='/')}", status_code=302)
        request.state.principal = found
        current.set(found)
        base.set(settings.base)
        return await call_next(request)

    def cookie(response: Response, name: str, value: str, seconds: int, path: str = "/") -> None:
        response.set_cookie(
            name,
            value,
            max_age=seconds,
            path=path,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
        )

    def set_session(response: Response, value: str) -> None:
        cookie(response, SESSION_COOKIE, value, SESSION_SECONDS)

    def end_session(response: Response) -> None:
        response.delete_cookie(SESSION_COOKIE, path="/")

    if isinstance(signin, password.Password):
        password.install(app, signin, set_session, end_session)
    else:
        _oidc_routes(app, signin, cookie, set_session, end_session)


def _oidc_routes(app: FastAPI, oidc: OIDC, cookie, set_session, end_session) -> None:
    settings = oidc.settings

    @app.get("/.well-known/oauth-protected-resource")
    def resource():
        return {
            "resource": f"{settings.base}/mcp",
            "authorization_servers": [settings.issuer],
            "bearer_methods_supported": ["header"],
        }

    @app.get("/auth/login")
    def login(next: str = "/"):
        url, value = oidc.login(next)
        response = RedirectResponse(url, status_code=302)
        cookie(response, LOGIN_COOKIE, value, LOGIN_SECONDS, path="/auth")
        return response

    @app.get("/auth/callback")
    def callback(request: Request):
        try:
            person, back = oidc.callback(
                dict(request.query_params), request.cookies.get(LOGIN_COOKIE)
            )
        except IdentityError as exc:
            page = (
                "<!doctype html><meta charset=utf-8><title>Migrate</title>"
                f"<p>Sign-in did not finish ({html.escape(exc.reason)}): "
                f"{html.escape(exc.detail)}.</p><p><a href=/auth/login>Try again</a></p>"
            )
            return HTMLResponse(page, status_code=403 if exc.status == 403 else 400)
        response = RedirectResponse(back, status_code=302)
        set_session(response, oidc.session_cookie(person))
        response.delete_cookie(LOGIN_COOKIE, path="/auth")
        return response

    @app.post("/auth/logout")
    def logout():
        response = RedirectResponse(oidc.logout_url(), status_code=303)
        end_session(response)
        return response
