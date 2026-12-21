"""A pretend OpenID provider for the tests: discovery, JWKS, authorize, token, introspection.

A small Starlette app; `FakeIdP.client()` is an httpx client onto it through
`httpx.MockTransport`, handed to `identity.OIDC` in place of the network. The RSA
key is made per test run. Nothing here is a real provider's address.
"""

import base64
import hashlib
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route
from starlette.testclient import TestClient

ISSUER = "https://id.example.com"
CLIENT_ID = "migrate-test-client"
CLIENT_SECRET = "client-secret-for-tests"
AUDIENCE = "migrate-project"
BASIC = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()


class FakeIdP:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-key-1"
        self.user = {"sub": "alice-sub", "email": "alice@example.com", "name": "Alice"}
        self.codes: dict[str, dict] = {}
        self.tokens: dict[str, dict] = {}  # access token -> introspection answer
        self.introspections = 0
        self.id_token_changes: dict = {}  # claims to override in the next ID token
        self.userinfo_extra: dict = {}  # claims userinfo adds to self.user
        self.scopes: list[str] = []  # the scope of each authorize request
        self.app = Starlette(
            routes=[
                Route("/.well-known/openid-configuration", self.discovery),
                Route("/keys", self.keys),
                Route("/authorize", self.authorize),
                Route("/token", self.token, methods=["POST"]),
                Route("/introspect", self.introspect, methods=["POST"]),
                Route("/userinfo", self.userinfo),
            ]
        )

    def client(self) -> httpx.Client:
        browser = TestClient(self.app, base_url=ISSUER)

        def handle(request: httpx.Request) -> httpx.Response:
            r = browser.request(
                request.method,
                str(request.url),
                headers=dict(request.headers),
                content=request.content,
                follow_redirects=False,
            )
            return httpx.Response(r.status_code, headers=r.headers.multi_items(), content=r.content)

        return httpx.Client(transport=httpx.MockTransport(handle))

    def grant(self, sub: str, email: str, **extra) -> str:
        """An access token the provider will say is active for `sub`."""
        token = secrets.token_urlsafe(24)
        self.tokens[token] = {
            "active": True,
            "sub": sub,
            "email": email,
            "iss": ISSUER,
            "aud": [AUDIENCE, CLIENT_ID],
            "exp": int(time.time()) + 3600,
        } | extra
        return token

    async def discovery(self, _request: Request):
        return JSONResponse(
            {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/keys",
                "introspection_endpoint": f"{ISSUER}/introspect",
                "userinfo_endpoint": f"{ISSUER}/userinfo",
                "end_session_endpoint": f"{ISSUER}/end_session",
            }
        )

    async def keys(self, _request: Request):
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return JSONResponse({"keys": [jwk | {"kid": self.kid, "use": "sig", "alg": "RS256"}]})

    async def authorize(self, request: Request):
        """Signs `self.user` in at once and sends the browser back with a code."""
        q = request.query_params
        assert q["response_type"] == "code" and q["client_id"] == CLIENT_ID
        assert q["code_challenge_method"] == "S256"
        self.scopes.append(q["scope"])
        code = secrets.token_urlsafe(16)
        self.codes[code] = {
            "challenge": q["code_challenge"],
            "nonce": q["nonce"],
            "redirect_uri": q["redirect_uri"],
        }
        back = {"code": code, "state": q["state"]}
        return RedirectResponse(f"{q['redirect_uri']}?{urlencode(back)}", status_code=302)

    def id_token(self, nonce: str) -> str:
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "iat": now,
            "exp": now + 300,
            "nonce": nonce,
        } | self.user
        claims |= self.id_token_changes
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})

    async def token(self, request: Request):
        if request.headers.get("authorization") != BASIC:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        form = await request.form()
        grant = self.codes.pop(form["code"], None)
        if grant is None or form["redirect_uri"] != grant["redirect_uri"]:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != grant["challenge"]:
            return JSONResponse({"error": "invalid_grant", "detail": "pkce"}, status_code=400)
        access = self.grant(self.user["sub"], self.user["email"])
        return JSONResponse(
            {
                "access_token": access,
                "token_type": "Bearer",
                "id_token": self.id_token(grant["nonce"]),
            }
        )

    async def introspect(self, request: Request):
        self.introspections += 1
        if request.headers.get("authorization") != BASIC:
            return JSONResponse({"error": "invalid_client"}, status_code=401)
        form = await request.form()
        return JSONResponse(self.tokens.get(form["token"], {"active": False}))

    async def userinfo(self, request: Request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not self.tokens.get(token, {}).get("active"):
            return JSONResponse({"error": "invalid_token"}, status_code=401)
        return JSONResponse(self.user | self.userinfo_extra)
