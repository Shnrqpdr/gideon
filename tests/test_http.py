import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from mcp import Client
from mcp.server.transport_security import TransportSecuritySettings

from gideon.auth import VaultAuth, hash_secret
from gideon.server import create_server

pytestmark = pytest.mark.anyio

URL = "https://gideon.test"
TOKEN = "static-token-0123456789"
PASSWORD = "correct horse battery staple"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
NO_HOST_CHECK = TransportSecuritySettings(enable_dns_rebinding_protection=False)
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def vault(make_vault, tmp_path, monkeypatch):
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    return make_vault({"ideas/a.md": "---\ntitle: A\n---\nbody\n"})


@pytest.fixture
async def http(vault):
    auth = VaultAuth(vault, URL, TOKEN, PASSWORD)
    server = create_server(vault, claude_homes=[], write=False, auth=auth)
    app = server.streamable_http_app(transport_security=NO_HOST_CHECK)
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url=URL) as client:
            yield client


async def initialize(http, token):
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {token}"}
    return await http.post("/mcp", json=INIT, headers=headers)


async def test_refuses_requests_without_a_valid_token(http):
    assert (await http.post("/mcp", json=INIT, headers=MCP_HEADERS)).status_code == 401
    assert (await initialize(http, "wrong-token-0123456789")).status_code == 401


async def test_accepts_the_static_token(http):
    assert (await initialize(http, TOKEN)).status_code == 200


async def test_oauth_sign_in_with_pkce(http):
    redirect = "http://127.0.0.1:9999/callback"
    client = (
        await http.post("/register", json={"redirect_uris": [redirect], "client_name": "App"})
    ).json()
    verifier = "v" * 64
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    start = await http.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client["client_id"],
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
        },
    )
    login = urlparse(start.headers["location"])
    request = parse_qs(login.query)["request"][0]
    page = await http.get(login.path, params={"request": request})
    assert "App" in page.text and "http://127.0.0.1:9999" in page.text

    wrong = await http.post(login.path, data={"request": request, "password": "nope"})
    assert wrong.status_code == 401
    ok = await http.post(login.path, data={"request": request, "password": PASSWORD})
    back = parse_qs(urlparse(ok.headers["location"]).query)
    assert back["state"] == ["xyz"]

    tokens = (
        await http.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": back["code"][0],
                "redirect_uri": redirect,
                "client_id": client["client_id"],
                "client_secret": client.get("client_secret", ""),
                "code_verifier": verifier,
            },
        )
    ).json()
    assert (await initialize(http, tokens["access_token"])).status_code == 200


async def test_locks_out_after_too_many_wrong_passwords(vault):
    auth = VaultAuth(vault, URL, None, PASSWORD)
    auth._failures["127.0.0.1"] = [9e18] * 10  # far-future failures stay in the window
    app = create_server(vault, claude_homes=[], auth=auth).streamable_http_app()
    auth._pending["r"] = (9e18, "c", None)
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=URL) as c:
        response = await c.post("/oauth/login", data={"request": "r", "password": PASSWORD})
    assert response.status_code == 429


async def test_a_new_password_revokes_old_tokens(vault):
    auth = VaultAuth(vault, URL, None, PASSWORD)
    issued = auth._issue("client", [])
    assert await auth.verify_token(issued.access_token)
    renewed = VaultAuth(vault, URL, None, "another password 0123")
    assert await renewed.verify_token(issued.access_token) is None


def test_refuses_missing_or_short_secrets(vault):
    with pytest.raises(ValueError, match="GIDEON_TOKEN or GIDEON_PASSWORD"):
        VaultAuth(vault, URL, None, None)
    with pytest.raises(ValueError, match="at least 16"):
        VaultAuth(vault, URL, "short", None)


async def test_read_only_server_offers_no_writing(vault):
    async with Client(create_server(vault, claude_homes=[], write=False)) as client:
        tools = (await client.list_tools()).tools
        assert tools and all(t.annotations.read_only_hint for t in tools)
        assert not (await client.list_prompts()).prompts


def test_refuses_plain_http_off_this_machine(vault):
    with pytest.raises(ValueError, match="https"):
        VaultAuth(vault, "http://example.org", TOKEN, None)
    VaultAuth(vault, "http://127.0.0.1:8765", TOKEN, None)


async def test_a_restart_with_the_same_password_keeps_tokens(vault, tmp_path):
    issued = VaultAuth(vault, URL, None, PASSWORD)._issue("client", [])
    assert await VaultAuth(vault, URL, None, PASSWORD).verify_token(issued.access_token)
    stored = b"".join(p.read_bytes() for p in (tmp_path / "cache").glob("*-auth.sqlite*"))
    assert hash_secret(PASSWORD).encode() not in stored


async def test_many_addresses_cannot_keep_guessing(vault):
    auth = VaultAuth(vault, URL, None, PASSWORD)
    auth._failures = {f"10.0.0.{i}": [9e18] * 9 for i in range(12)}
    auth._pending["r"] = (9e18, "c", None)
    app = create_server(vault, claude_homes=[], auth=auth).streamable_http_app()
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=URL) as c:
        response = await c.post("/oauth/login", data={"request": "r", "password": PASSWORD})
    assert response.status_code == 429


async def test_refuses_redirect_uris_with_a_user_name(http):
    body = {"redirect_uris": ["https://claude.ai@evil.example/cb"]}
    assert (await http.post("/register", json=body)).status_code == 400


def test_display_target_hides_paths_and_spells_out_hosts():
    from gideon.auth import _display_target

    assert _display_target("http://127.0.0.1:9999/cb?x=1") == "http://127.0.0.1:9999"
    assert _display_target("https://bücher.example/cb") == "https://xn--bcher-kva.example"
    assert _display_target("cursor://anysphere.cursor/cb") == "cursor://anysphere.cursor"
