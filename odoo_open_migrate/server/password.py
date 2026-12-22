"""One shared password instead of an OpenID provider: a self-hoster's sign-in.

Chosen at startup by `OOM_PASSWORD` or `OOM_PASSWORD_FILE` (12 characters or
more), never beside OIDC (`two_sign_ins`). For one person or a small team:
whoever signs in is `identity.LOCAL`, the owner of every job, as in local mode.

- **Browser**: `/auth/login` shows `web/signin.html` and takes `POST` with
  `{"password", "next"}`. The compare is constant-time. After 5 wrong tries
  from one address, or 100 from everyone, in 15 minutes the next ones are
  `too_many_tries`, right or wrong. Then the same signed session cookie as
  with OIDC, with a key that holds the password too: a new password ends
  every session.
- **API and MCP**: `Authorization: Bearer <OOM_API_TOKEN>`, a value of its
  own of 32 characters or more. Unset, no bearer token gets in. The password
  is never a bearer token.

`OOM_BASE_URL` is needed, https unless it is loopback. `OOM_SESSION_SECRET`
is optional here: unset, the key is random per process, so a restart signs
everyone out and ends the signed links.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from ipaddress import IPv6Address, ip_address
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from .identity import (
    BASE_ENV,
    LOCAL,
    SECRET_ENV,
    SESSION_SECONDS,
    IdentityError,
    Principal,
    Signer,
    Site,
    check_secret,
    check_url,
    safe_next,
)

PASSWORD_ENV = "OOM_PASSWORD"
FILE_ENV = "OOM_PASSWORD_FILE"
TOKEN_ENV = "OOM_API_TOKEN"
MIN_PASSWORD, MAX_PASSWORD = 12, 1024
API_TOKEN = re.compile(r"[!-~]{32,1024}")
MAX_BODY = 16 * 1024  # bytes of a sign-in's JSON
TRIES, ALL_TRIES, WINDOW = 5, 100, 15 * 60  # wrong ones: per address, from everyone, seconds

WEB = Path(__file__).parent / "web"
PAGE = WEB / "signin.html"
# What the sign-in page itself needs, open without a session.
ASSETS = frozenset({"/app.css", "/ui.js", "/signin.js", "/logo.png", "/fonts/murecho-latin.woff2"})


@dataclass(frozen=True)
class PasswordSettings(Site):
    password: str = field(repr=False)
    api_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env=None) -> "PasswordSettings | None":
        """The settings, or None without a password; half of them is a refusal."""
        env = os.environ if env is None else env
        value, file = env.get(PASSWORD_ENV) or "", (env.get(FILE_ENV) or "").strip()
        token = (env.get(TOKEN_ENV) or "").strip()
        if (value or file or token) and any(
            name.startswith("OOM_OIDC_") and (v or "").strip() for name, v in env.items()
        ):
            raise IdentityError(
                "two_sign_ins",
                f"choose one: {PASSWORD_ENV} (with {TOKEN_ENV}) or the OOM_OIDC_* settings",
                500,
            )
        if value and file:
            raise IdentityError("two_passwords", f"set {PASSWORD_ENV} or {FILE_ENV}, not both", 500)
        if file:
            value = _read(file)
        elif not value:
            if token:
                raise IdentityError(
                    "password_incomplete", f"{TOKEN_ENV} wants {PASSWORD_ENV} as well", 500
                )
            return None
        if not MIN_PASSWORD <= len(value) <= MAX_PASSWORD:
            raise IdentityError(
                "bad_password",
                f"the password wants {MIN_PASSWORD} to {MAX_PASSWORD} characters",
                500,
            )
        if token and (not API_TOKEN.fullmatch(token) or token == value):
            raise IdentityError(
                "bad_api_token",
                f"{TOKEN_ENV} wants 32 to 1024 ASCII characters, no spaces, and not the password",
                500,
            )
        base = (env.get(BASE_ENV) or "").strip()
        if not base:
            raise IdentityError("password_incomplete", f"set {BASE_ENV} as well", 500)
        check_url("base URL", base)
        secret = (env.get(SECRET_ENV) or "").strip()
        if secret:
            check_secret(secret)
        return cls(
            base_url=base,
            session_secret=secret or secrets.token_urlsafe(32),
            password=value,
            api_token=token,
        )


def _read(file: str) -> str:
    try:
        return Path(file).read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeDecodeError) as exc:
        raise IdentityError(
            "bad_password_file", f"{FILE_ENV} {file} cannot be read ({type(exc).__name__})", 500
        ) from None


def _same(a: str, b: str) -> bool:
    """Constant-time, and the same time whatever the length."""
    one, two = (hashlib.sha256(x.encode("utf-8", "surrogatepass")).digest() for x in (a, b))
    return hmac.compare_digest(one, two)


class Tries:
    """The wrong passwords of the last 15 minutes. `ALL_TRIES` also bounds what it holds."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.wrong: deque[tuple[float, str]] = deque()
        self.lock = threading.Lock()

    @staticmethod
    def _who(address: str) -> str:
        """An IPv6 caller has a whole /64, so that counts as one address."""
        try:
            ip = ip_address(address)
        except ValueError:
            return address
        if isinstance(ip, IPv6Address) and ip.ipv4_mapped is None:
            return str(int(ip) >> 64)
        return str(ip)

    def check(self, address: str, right: Callable[[], bool]) -> bool:
        """`right()`, unless there were too many wrong ones: then it is not even asked."""
        who = self._who(address)
        with self.lock:  # one at a time, so tries sent together cannot slip past the count
            now = self.clock()
            while self.wrong and self.wrong[0][0] <= now - WINDOW:
                self.wrong.popleft()
            mine = [at for at, a in self.wrong if a == who]
            full = mine if len(mine) >= TRIES else [at for at, _ in self.wrong]
            if len(mine) >= TRIES or len(self.wrong) >= ALL_TRIES:
                raise TooManyTries(int(full[0] + WINDOW - now) + 1)
            if right():
                self.wrong = deque(x for x in self.wrong if x[1] != who)
                return True
            self.wrong.append((now, who))
            return False


class TooManyTries(IdentityError):
    def __init__(self, seconds: int):
        minutes = -(-seconds // 60)
        wait = "a minute" if minutes == 1 else f"{minutes} minutes"
        super().__init__("too_many_tries", f"Too many wrong passwords. Try again in {wait}.", 429)
        self.seconds = seconds


class Password:
    """The password sign-in, with the same calls `gate.py` makes on `identity.OIDC`."""

    def __init__(self, settings: PasswordSettings):
        self.settings = settings
        self.tries = Tries()
        self.sessions = Signer(settings.session_secret, f"password-session\0{settings.password}")

    def sign_in(self, password: str, address: str) -> bool:
        return self.tries.check(address, lambda: _same(password, self.settings.password))

    def session_cookie(self, who: Principal) -> str:
        return self.sessions.dumps({"sub": who.sub}, SESSION_SECONDS)

    def session(self, cookie: str | None) -> Principal | None:
        data = self.sessions.loads(cookie)
        return LOCAL if data and data.get("sub") == LOCAL.sub else None

    def introspect(self, token: str) -> Principal | None:
        want = self.settings.api_token
        return LOCAL if want and _same(token, want) else None


def _error(status: int, reason: str, detail: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"reason": reason, "detail": detail}, status_code=status, headers=headers)


async def _body(request: Request) -> dict | None:
    """The sign-in's JSON object, or None. Read up to a cap: nobody has signed in yet."""
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("password"), str) else None


def install(
    app: FastAPI,
    signin: Password,
    set_session: Callable[[Response, str], None],
    end_session: Callable[[Response], None],
) -> None:
    """The `/auth` routes. `gate.py` leaves them open and owns the cookie."""

    @app.get("/auth/login")
    def page():
        return FileResponse(PAGE, media_type="text/html", headers={"Cache-Control": "no-store"})

    @app.post("/auth/login")
    async def login(request: Request):
        origin = request.headers.get("origin")
        if origin and origin != signin.settings.origin:
            here = signin.settings.base
            return _error(403, "bad_origin", f"Open this page at {here} and sign in there.")
        data = await _body(request)
        if data is None:
            return _error(422, "bad_request", "Send a JSON object with the password.")
        address = request.client.host if request.client else ""
        try:
            right = signin.sign_in(data["password"], address)
        except TooManyTries as exc:
            wait = {"Retry-After": str(exc.seconds)}
            return _error(exc.status, exc.reason, exc.detail, wait)
        if not right:
            return _error(401, "wrong_password", "That is not the password.")
        back = data.get("next")
        response = JSONResponse({"next": safe_next(back if isinstance(back, str) else None)})
        set_session(response, signin.session_cookie(LOCAL))
        return response

    @app.post("/auth/logout")
    def logout():
        response = RedirectResponse("/auth/login", status_code=303)
        end_session(response)
        return response
