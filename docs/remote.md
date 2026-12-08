# Remote access

`gideon serve --http HOST:PORT` serves the vault over MCP Streamable HTTP at `/mcp`, for clients that cannot start a local process, such as the Claude web and mobile apps. Use it behind a reverse proxy that terminates HTTPS.

```bash
export GIDEON_TOKEN="$(openssl rand -hex 24)"      # for clients that can set a header
export GIDEON_PASSWORD="a long password you type"  # for clients that sign in with OAuth
gideon serve --vault ~/notes --http 127.0.0.1:8765 --public-url https://notes.example.com
```

## What is protected

- Every request to `/mcp` needs a bearer token. Without `GIDEON_TOKEN` and `GIDEON_PASSWORD`, the server refuses to start.
- The server is read-only: the tools that create, edit, rename, or fix notes, and the prompts that use them, are left out. `--allow-writes` adds them.
- Off this machine, the public URL must be `https://`.
- Access and refresh tokens are stored only as SHA-256 hashes, in the OS cache folder (`GIDEON_CACHE_DIR` overrides it). Access tokens last one hour. Refresh tokens last 30 days and work once.
- Ten wrong passwords from one IP address, or a hundred from all of them, lock the sign-in page for 15 minutes. Behind a proxy, set `FORWARDED_ALLOW_IPS` to the proxy's address so Gideon sees the client's address.
- Changing `GIDEON_PASSWORD` revokes every OAuth grant on the next start.

## Authentication

| Method | For | How |
|---|---|---|
| Static token | Clients that let you set a header: Claude Code, Cursor, VS Code, scripts | `Authorization: Bearer <GIDEON_TOKEN>` |
| OAuth 2.1 with PKCE | Clients that only ask for a URL: Claude web, desktop, and mobile | The client registers itself and opens Gideon's sign-in page, which asks for `GIDEON_PASSWORD` |

Claude Code:

```bash
claude mcp add --transport http gideon https://notes.example.com/mcp \
  --header "Authorization: Bearer <GIDEON_TOKEN>"
```

Claude apps: add a custom connector with the URL `https://notes.example.com/mcp`, then sign in with the password.

## Options

| Setting | Default | Meaning |
|---|---|---|
| `--http HOST:PORT` | off (stdio) | Address to listen on. Use `0.0.0.0:PORT` inside a container. |
| `--public-url`, `GIDEON_PUBLIC_URL` | `http://HOST:PORT` | The URL clients use, without `/mcp`. OAuth metadata and redirects use it. |
| `GIDEON_TOKEN` | none | Static bearer token, at least 16 characters. |
| `GIDEON_PASSWORD` | none | Sign-in password, at least 16 characters. Without it, OAuth is off. |
| `--allow-writes` | off | Offer the tools that write. |

## Proxy routes

Send these paths to Gideon and keep the original `Host` header. Don't buffer responses, because `/mcp` streams.

`/mcp`, `/authorize`, `/token`, `/register`, `/revoke`, `/oauth/login`, `/.well-known/oauth-authorization-server`, `/.well-known/oauth-protected-resource/mcp`
