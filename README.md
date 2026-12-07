# Gideon

Gideon is a local [MCP](https://modelcontextprotocol.io) server that keeps a markdown knowledge base, such as an Obsidian vault or a plain folder of notes, consistent with an explicit schema. Your AI client (Claude, ChatGPT, Cursor, Copilot) does the thinking; Gideon gives it fast search, reliable reads, and a checker that knows your vault's rules.

> Status: early development. Nothing is published yet.

## Develop

You need [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run gideon --version
uv run ruff check && uv run ruff format --check
uv run pytest
```

See [docs/README.md](docs/README.md) for the rest of the documentation.

## License

[Apache-2.0](LICENSE)
