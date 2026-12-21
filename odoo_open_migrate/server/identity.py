"""Who is calling: a person signed in through OpenID Connect, or local use.

The code is generic OIDC. Pantalytics points it at its own Zitadel, so the
accounts are the same as Odoo MCP Pro's; a self-hoster points it at theirs.

- **Browser**: Authorization Code with PKCE (S256). `/auth/login` keeps the
  state, the verifier and the nonce in a signed cookie that lives ten
  minutes (no state on the server); `/auth/callback` swaps the code, checks
  the ID token (signature against the issuer's JWKS, RS256; iss, aud, exp,
  nonce) and sets the session: a signed cookie with sub, email and name for
  eight hours.
- **API and MCP**: a bearer token, checked with the issuer's token
  introspection (RFC 7662) using this app's client credentials, `active`
  required, the answer kept 60 seconds.

Settings come from the environment (`OOM_OIDC_ISSUER` and the rest, see
`Settings.from_env`). Without `OOM_OIDC_ISSUER` there is no sign-in: local
mode, loopback only, every job owned by `local`. Half a configuration is a
refusal, never local mode.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import httpx
import jwt

SESSION_SECONDS = 8 * 60 * 60
LOGIN_SECONDS = 10 * 60
INTROSPECTION_SECONDS = 60
CACHE_MAX = 4096
LEEWAY = 60
SCOPES = "openid email profile"
CALLBACK = "/auth/callback"

ENV = {
    "issuer": "OOM_OIDC_ISSUER",
    "client_id": "OOM_OIDC_CLIENT_ID",
    "client_secret": "OOM_OIDC_CLIENT_SECRET",
    "session_secret": "OOM_SESSION_SECRET",
    "base_url": "OOM_BASE_URL",
}
AUDIENCE_ENV = "OOM_OIDC_AUDIENCE"


class IdentityError(Exception):
    """Sign-in or a token check did not work. `reason` is a fixed word."""

    def __init__(self, reason: str, detail: str, status: int = 401):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.status = status


@dataclass(frozen=True)
class Principal:
    """The person a request is for. `sub` owns the jobs; email is for the screens."""

    sub: str
    email: str = ""
    name: str = ""


LOCAL = Principal("local")


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return host == "localhost"


@dataclass(frozen=True)
class Settings:
    issuer: str
    client_id: str
    client_secret: str
    session_secret: str
    base_url: str
    audience: str = ""

    @classmethod
    def from_env(cls, env=None) -> "Settings | None":
        """The OIDC settings, or None for local mode (no `OOM_OIDC_ISSUER`)."""
        env = os.environ if env is None else env
        values = {key: (env.get(name) or "").strip() for key, name in ENV.items()}
        if not values["issuer"]:
            return None
        missing = [ENV[k] for k, v in values.items() if not v]
        if missing:
            raise IdentityError("oidc_incomplete", f"set {', '.join(missing)} as well", 500)
        settings = cls(**values, audience=(env.get(AUDIENCE_ENV) or "").strip())
        settings.check()
        return settings

    def check(self) -> None:
        for name, url in (("issuer", self.issuer), ("base URL", self.base_url)):
            parts = urlsplit(url)
            if parts.scheme != "https" and not (
                parts.scheme == "http" and loopback(parts.hostname or "")
            ):
                raise IdentityError("not_https", f"the {name} {url} is not https", 500)
        if len(self.session_secret) < 32:
            raise IdentityError(
                "weak_session_secret", "OOM_SESSION_SECRET wants 32 characters or more", 500
            )

    @property
    def base(self) -> str:
        return self.base_url.rstrip("/")

    @property
    def origin(self) -> str:
        parts = urlsplit(self.base_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def secure_cookies(self) -> bool:
        return not loopback(urlsplit(self.base_url).hostname or "")


class Signer:
    """Signed, expiring JSON in a cookie: `<payload>.<hmac>`, both base64url."""

    def __init__(self, secret: str, purpose: str):
        self.key = hashlib.sha256(f"{purpose}\0{secret}".encode()).digest()

    @staticmethod
    def _b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    @staticmethod
    def _unb64(text: str) -> bytes:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))

    def dumps(self, data: dict, seconds: int) -> str:
        body = self._b64(json.dumps(data | {"exp": int(time.time()) + seconds}).encode())
        mac = hmac.new(self.key, body.encode(), hashlib.sha256).digest()
        return f"{body}.{self._b64(mac)}"

    def loads(self, value: str | None) -> dict | None:
        if not value or value.count(".") != 1:
            return None
        body, mac = value.split(".")
        want = hmac.new(self.key, body.encode(), hashlib.sha256).digest()
        try:
            if not hmac.compare_digest(want, self._unb64(mac)):
                return None
            data = json.loads(self._unb64(body))
        except (ValueError, TypeError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("exp"), int):
            return None
        return data if data["exp"] > time.time() else None


def _why(exc: Exception) -> str:
    """A few words for a failed call: the status, or the kind of error."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def safe_next(path: str | None) -> str:
    """Only a path on this site, never another site (no open redirect)."""
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


class OIDC:
    """One OpenID provider: discovery, login, ID tokens, introspection, sessions."""

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.settings = settings
        self.http = http or httpx.Client(timeout=10.0)
        self.config: dict = {}
        self.jwks: dict = {}
        self.sessions = Signer(settings.session_secret, "session")
        self.logins = Signer(settings.session_secret, "login")
        self._cache: dict[str, tuple[float, Principal | None]] = {}
        self._lock = threading.Lock()

    # -- discovery -----------------------------------------------------------------

    def _get_json(self, url: str, what: str) -> dict:
        try:
            r = self.http.get(url)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise IdentityError(
                "oidc_discovery_failed", f"{what} at {url} did not answer ({_why(exc)})", 503
            ) from None
        if not isinstance(data, dict):
            raise IdentityError(
                "oidc_discovery_failed", f"{what} at {url} is not a JSON object", 503
            )
        return data

    def discover(self) -> "OIDC":
        """Read `<issuer>/.well-known/openid-configuration` and the issuer's keys."""
        issuer = self.settings.issuer.rstrip("/")
        config = self._get_json(f"{issuer}/.well-known/openid-configuration", "discovery")
        if config.get("issuer", "").rstrip("/") != issuer:
            raise IdentityError(
                "oidc_discovery_failed", f"the provider calls itself {config.get('issuer')!r}", 503
            )
        need = ("authorization_endpoint", "token_endpoint", "jwks_uri", "introspection_endpoint")
        missing = [k for k in need if not config.get(k)]
        if missing:
            raise IdentityError(
                "oidc_discovery_failed", f"discovery has no {', '.join(missing)}", 503
            )
        self.config = config
        self.jwks = self._get_json(config["jwks_uri"], "the JWKS")
        return self

    # -- browser login -------------------------------------------------------------

    def login(self, next_path: str | None) -> tuple[str, str]:
        """The provider's authorize URL and the login cookie that goes with it."""
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = Signer._b64(hashlib.sha256(verifier.encode()).digest())
        query = {
            "response_type": "code",
            "client_id": self.settings.client_id,
            "redirect_uri": self.settings.base + CALLBACK,
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        cookie = self.logins.dumps(
            {"state": state, "nonce": nonce, "verifier": verifier, "next": safe_next(next_path)},
            LOGIN_SECONDS,
        )
        return f"{self.config['authorization_endpoint']}?{urlencode(query)}", cookie

    def callback(self, params: dict, cookie: str | None) -> tuple[Principal, str]:
        """Finish the login: the person and the path to go back to."""
        login = self.logins.loads(cookie)
        if login is None:
            raise IdentityError(
                "login_expired", "the sign-in took too long or was not started here"
            )
        if params.get("error"):
            raise IdentityError("idp_refused", f"the provider said {params['error']}")
        if not hmac.compare_digest(str(params.get("state", "")), login["state"]):
            raise IdentityError("bad_state", "the sign-in answer is not for this browser")
        code = params.get("code")
        if not code:
            raise IdentityError("no_code", "the provider sent no code")
        try:
            r = self.http.post(
                self.config["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.settings.base + CALLBACK,
                    "code_verifier": login["verifier"],
                },
                auth=(self.settings.client_id, self.settings.client_secret),
            )
            r.raise_for_status()
            id_token = r.json()["id_token"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise IdentityError(
                "token_exchange_failed", f"the code swap failed ({_why(exc)})"
            ) from None
        claims = self.verify_id_token(id_token, login["nonce"])
        principal = Principal(claims["sub"], claims.get("email", ""), claims.get("name", ""))
        return principal, login["next"]

    def _key(self, kid: str | None):
        for refresh in (False, True):
            if refresh:
                self.jwks = self._get_json(self.config["jwks_uri"], "the JWKS")
            for jwk in self.jwks.get("keys", []):
                if jwk.get("kid") == kid and jwk.get("kty") == "RSA":
                    return jwt.PyJWK(jwk, algorithm="RS256").key
        raise IdentityError("bad_id_token", f"the issuer has no key {kid!r}")

    def verify_id_token(self, token: str, nonce: str) -> dict:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise IdentityError("bad_id_token", f"signed with {header.get('alg')!r}, not RS256")
            claims = jwt.decode(
                token,
                self._key(header.get("kid")),
                algorithms=["RS256"],
                audience=self.settings.client_id,
                issuer=self.config["issuer"],
                leeway=LEEWAY,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            raise IdentityError(
                "bad_id_token", f"the ID token does not check out ({exc})"
            ) from None
        aud = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if len(aud) > 1 and claims.get("azp") != self.settings.client_id:
            raise IdentityError("bad_id_token", "the ID token was made for another app")
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise IdentityError("bad_id_token", "the ID token's nonce is not this sign-in's")
        return claims

    def logout_url(self) -> str:
        end = self.config.get("end_session_endpoint")
        if not end:
            return "/"
        query = {
            "client_id": self.settings.client_id,
            "post_logout_redirect_uri": self.settings.base + "/",
        }
        return f"{end}?{urlencode(query)}"

    # -- sessions ------------------------------------------------------------------

    def session_cookie(self, who: Principal) -> str:
        return self.sessions.dumps(
            {"sub": who.sub, "email": who.email, "name": who.name}, SESSION_SECONDS
        )

    def session(self, cookie: str | None) -> Principal | None:
        data = self.sessions.loads(cookie)
        if not data or not data.get("sub"):
            return None
        return Principal(data["sub"], data.get("email", ""), data.get("name", ""))

    # -- bearer tokens -------------------------------------------------------------

    def introspect(self, token: str) -> Principal | None:
        """The person a bearer token is for, or None when it is not active."""
        key = hashlib.sha256(token.encode()).hexdigest()
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > now:
                return hit[1]
        try:
            r = self.http.post(
                self.config["introspection_endpoint"],
                data={"token": token, "token_type_hint": "access_token"},
                auth=(self.settings.client_id, self.settings.client_secret),
            )
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise IdentityError(
                "idp_unreachable", f"token introspection failed ({_why(exc)})", 503
            ) from None
        who = self._active(data if isinstance(data, dict) else {})
        until = now + INTROSPECTION_SECONDS
        if who and isinstance(data.get("exp"), int | float):
            until = min(until, now + data["exp"] - time.time())
        with self._lock:
            if len(self._cache) >= CACHE_MAX:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
                if len(self._cache) >= CACHE_MAX:
                    self._cache.clear()
            self._cache[key] = (until, who)
        return who

    def _active(self, data: dict) -> Principal | None:
        if data.get("active") is not True or not data.get("sub"):
            return None
        if data.get("iss") and data["iss"].rstrip("/") != self.settings.issuer.rstrip("/"):
            return None
        if isinstance(data.get("exp"), int | float) and data["exp"] <= time.time():
            return None
        if self.settings.audience:
            aud = data.get("aud", [])
            if self.settings.audience not in (aud if isinstance(aud, list) else [aud]):
                return None
        return Principal(data["sub"], data.get("email", ""), data.get("name", ""))
