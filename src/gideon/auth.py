"""Authentication for serving a vault over HTTP: a static token and OAuth 2.1 with PKCE.

Clients that can set a header send `Authorization: Bearer <token>`. The others sign in
with OAuth: they register, and Gideon's authorization page asks for a password. Access
and refresh tokens are stored only as SHA-256 hashes, in the OS cache folder.
"""

import hashlib
import hmac
import html
import json
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from gideon.index import cache_dir

LOGIN_PATH = "/oauth/login"
MIN_SECRET_LENGTH = 16
ACCESS_TTL = 3600
REFRESH_TTL = 30 * 24 * 3600
CODE_TTL = 300
PENDING_TTL = 600
MAX_CLIENTS = 500
MAX_FAILURES = 10
MAX_TOTAL_FAILURES = 100  # from all addresses, so many addresses cannot keep guessing
FAILURE_WINDOW = 900
STATIC_CLIENT = "static-token"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, info TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (
    hash TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL, expires_at INTEGER
);
"""

_LOGIN_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Gideon: sign in</title></head>
<body style="font-family: sans-serif; max-width: 26rem; margin: 4rem auto; padding: 0 1rem">
<h1>Gideon</h1>
<p><strong>{client}</strong> asks to access your vault.
After you allow it, you go back to <strong>{target}</strong>.</p>
<p style="color: #b00">{error}</p>
<form method="post">
<input type="hidden" name="request" value="{request}">
<label for="password">Password</label><br>
<input id="password" name="password" type="password" autofocus required
 autocomplete="current-password" style="width: 100%; margin: .5rem 0 1rem">
<button type="submit">Allow access</button>
</form></body></html>"""


def _stamp(password: str | None, salt: bytes) -> str:
    if not password:
        return ""
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def _display_target(uri: str) -> str:
    """Return the scheme, host, and port of a redirect URI, as safe to show a user."""
    url = urlparse(uri)
    if not url.hostname:
        return url.scheme + ":"  # an app's own scheme, such as cursor:
    host = url.hostname.encode("idna").decode() if not url.hostname.isascii() else url.hostname
    return f"{url.scheme}://{host}" + (f":{url.port}" if url.port else "")


def hash_secret(secret: str) -> str:
    """Return the hex SHA-256 of a token, the only form in which tokens are stored."""
    return hashlib.sha256(secret.encode()).hexdigest()


class VaultAuth:
    """OAuth authorization server and token verifier for one vault's HTTP server."""

    def __init__(
        self, root: Path, public_url: str, token: str | None, password: str | None
    ) -> None:
        """Open the token store for a vault.

        Args:
            root: The vault root; each vault has its own store.
            public_url: The URL clients reach the server at, without `/mcp`.
            token: The static bearer token, or None to accept only OAuth tokens.
            password: The password the authorization page asks for, or None to turn
                OAuth sign-in off.

        Raises:
            ValueError: Neither a token nor a password was given, one is too short, or
                the public URL is plain HTTP on a host other than this machine.
        """
        url = urlparse(public_url)
        if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError(f"the public URL must use https:// (got {public_url})")
        if not token and not password:
            raise ValueError("serving over HTTP needs GIDEON_TOKEN or GIDEON_PASSWORD")
        for name, value in (("token", token), ("password", password)):
            if value and len(value) < MIN_SECRET_LENGTH:
                raise ValueError(f"the {name} must have at least {MIN_SECRET_LENGTH} characters")
        self.public_url = public_url.rstrip("/")
        self._token_hash = hash_secret(token) if token else None
        self._password_hash = hash_secret(password) if password else None
        self._pending: dict[str, tuple[float, str, AuthorizationParams]] = {}
        self._codes: dict[str, AuthorizationCode] = {}
        self._failures: dict[str, list[float]] = {}
        key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
        path = cache_dir() / f"{key}-auth.sqlite"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.chmod(0o600)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.executescript(_SCHEMA_SQL)
        # A new password revokes every grant made with the old one. The stamp is a salted
        # scrypt, so the file does not make the password cheap to guess.
        row = self._db.execute("SELECT value FROM meta WHERE key = 'password'").fetchone()
        salt = bytes.fromhex(row[0].split(":")[0]) if row and ":" in row[0] else b""
        if row is None or row[0] != _stamp(password, salt):
            self._db.execute("DELETE FROM tokens")
            fresh = _stamp(password, secrets.token_bytes(16))
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('password', ?)", (fresh,))

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """Return a registered client, or None."""
        row = self._db.execute("SELECT info FROM clients WHERE id = ?", (client_id,)).fetchone()
        return OAuthClientInformationFull.model_validate_json(row[0]) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Store a client that registered itself, while OAuth sign-in is on."""
        if self._password_hash is None:
            raise RegistrationError("invalid_client_metadata", "OAuth sign-in is turned off")
        if any(urlparse(str(uri)).username for uri in client_info.redirect_uris or []):
            raise RegistrationError("invalid_redirect_uri", "redirect URIs cannot hold a user name")
        (count,) = self._db.execute("SELECT COUNT(*) FROM clients").fetchone()
        if count >= MAX_CLIENTS:
            raise RegistrationError("invalid_client_metadata", "too many registered clients")
        self._db.execute(
            "INSERT OR REPLACE INTO clients VALUES (?, ?)",
            (client_info.client_id, client_info.model_dump_json()),
        )

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        """Send the user to the password page for this authorization request."""
        if self._password_hash is None:
            raise AuthorizeError("access_denied", "OAuth sign-in is turned off")
        now = time.time()
        self._pending = {k: v for k, v in self._pending.items() if v[0] > now}
        request = secrets.token_urlsafe(24)
        self._pending[request] = (now + PENDING_TTL, client.client_id or "", params)
        return f"{self.public_url}{LOGIN_PATH}?request={request}"

    async def login(self, request: Request) -> Response:
        """Show the password page, and on a correct password send the client its code."""
        if request.method == "GET":
            pending_id = request.query_params.get("request", "")
            return self._login_page(pending_id, "")
        form = await request.form()
        pending_id = str(form.get("request", ""))
        pending = self._pending.get(pending_id)
        if pending is None or pending[0] < time.time():
            return HTMLResponse("This sign-in request expired. Start again from the app.", 400)
        ip = request.client.host if request.client else ""
        now = time.time()
        self._failures = {
            k: kept
            for k, v in self._failures.items()
            if (kept := [t for t in v if t > now - FAILURE_WINDOW])
        }
        recent = self._failures.get(ip, [])
        total = sum(len(v) for v in self._failures.values())
        if len(recent) >= MAX_FAILURES or total >= MAX_TOTAL_FAILURES:
            return HTMLResponse("Too many wrong passwords. Try again later.", 429)
        given = hash_secret(str(form.get("password", "")))
        if not hmac.compare_digest(given, self._password_hash or ""):
            self._failures[ip] = [*recent, now]
            return self._login_page(pending_id, "Wrong password.", status=401)
        self._failures.pop(ip, None)
        del self._pending[pending_id]
        _, client_id, params = pending
        code = secrets.token_urlsafe(32)
        self._codes[hash_secret(code)] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=now + CODE_TTL,
            client_id=client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
        )
        target = construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        return RedirectResponse(target, status_code=302)

    def _login_page(self, pending_id: str, error: str, status: int = 200) -> Response:
        pending = self._pending.get(pending_id)
        if pending is None:
            return HTMLResponse("This sign-in request expired. Start again from the app.", 400)
        client = html.escape(pending[1])
        row = self._db.execute("SELECT info FROM clients WHERE id = ?", (pending[1],)).fetchone()
        if row and (name := json.loads(row[0]).get("client_name")):
            client = html.escape(name)
        # Anyone can register a client under any name; the redirect host shows who gets in.
        target = _display_target(str(pending[2].redirect_uri))
        page = _LOGIN_HTML.format(
            client=client,
            target=html.escape(target),
            error=html.escape(error),
            request=html.escape(pending_id),
        )
        # The page asks for a password: never let another site frame it.
        headers = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}
        return HTMLResponse(page, status, headers=headers)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        """Return an unexpired code issued to this client, or None."""
        code = self._codes.get(hash_secret(authorization_code))
        if code is None or code.client_id != client.client_id or code.expires_at < time.time():
            return None
        return code

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        """Spend a code on a new access and refresh token."""
        self._codes.pop(hash_secret(authorization_code.code), None)
        return self._issue(client.client_id or "", authorization_code.scopes)

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        """Return an unexpired refresh token of this client, or None."""
        data = self._load("refresh", refresh_token)
        if data is None or data["client_id"] != client.client_id:
            return None
        return RefreshToken(token=refresh_token, **data)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        """Spend a refresh token on a new access and refresh token."""
        # Refresh tokens rotate: each one works once.
        self._db.execute("DELETE FROM tokens WHERE hash = ?", (hash_secret(refresh_token.token),))
        return self._issue(client.client_id or "", scopes or refresh_token.scopes)

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Check a bearer token: the static one, or an unexpired OAuth access token."""
        if self._token_hash and hmac.compare_digest(hash_secret(token), self._token_hash):
            return AccessToken(token=token, client_id=STATIC_CLIENT, scopes=[])
        data = self._load("access", token)
        return AccessToken(token=token, **data) if data else None

    async def verify_token(self, token: str) -> AccessToken | None:
        """Check a bearer token, for the MCP endpoint."""
        return await self.load_access_token(token)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Forget a token."""
        self._db.execute("DELETE FROM tokens WHERE hash = ?", (hash_secret(token.token),))

    def _issue(self, client_id: str, scopes: list[str]) -> OAuthToken:
        now = int(time.time())
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        for kind, token, ttl in (("access", access, ACCESS_TTL), ("refresh", refresh, REFRESH_TTL)):
            data = {"client_id": client_id, "scopes": scopes, "expires_at": now + ttl}
            self._db.execute(
                "INSERT INTO tokens VALUES (?, ?, ?, ?)",
                (hash_secret(token), kind, json.dumps(data), now + ttl),
            )
        self._db.execute("DELETE FROM tokens WHERE expires_at < ?", (now,))
        return OAuthToken(
            access_token=access,
            expires_in=ACCESS_TTL,
            scope=" ".join(scopes) or None,
            refresh_token=refresh,
        )

    def _load(self, kind: str, token: str) -> dict | None:
        row = self._db.execute(
            "SELECT data FROM tokens WHERE hash = ? AND kind = ? AND expires_at >= ?",
            (hash_secret(token), kind, int(time.time())),
        ).fetchone()
        return json.loads(row[0]) if row else None
