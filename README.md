# Gideon

Gideon is a local [MCP](https://modelcontextprotocol.io) server that keeps a markdown knowledge base, such as an Obsidian vault or a plain folder of notes, consistent with an explicit schema. Your AI client (Claude, ChatGPT, Cursor, Copilot) does the thinking; Gideon gives it fast search, reliable reads, and a checker that knows your vault's rules.

- **Search** every note by words, ignoring case and accents, filtered by folder, type, status, or tag.
- **Read** a note with its frontmatter, resolved links, and the notes that link back to it.
- **Check** the vault against a schema: required frontmatter, file naming, broken links, orphan notes, near-duplicate tags.
- **Stay out of the way**: your notes stay plain markdown files. Gideon calls no AI model and makes no network calls; its index lives in your cache folder, not in the vault.

> Status: early development. The server is read-only for now; writing and adapting notes come next.

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python for you. Until Gideon is on PyPI, run it straight from GitHub:

```bash
uvx --from git+https://github.com/Shnrqpdr/gideon gideon --version
```

```
gideon 0.1.0
```

To keep commands short below, make an alias: `alias gideon='uvx --from git+https://github.com/Shnrqpdr/gideon gideon'`.

### 1. Describe your vault

Gideon learns the rules your vault already follows:

```bash
gideon schema infer --vault ~/notes
```

```yaml
# Inferred by gideon 0.1.0. Review it, then save as .gideon/schema.yaml.
version: 1
required_fields:
- title
- date
- tags
- type
folders:
  daily:
    required_fields: []
  ideas:
    type: idea
    status:
    - seed
    naming: slug
  projects:
    type: project
    status:
    - active
    naming: slug
```

Review it, fix what is wrong, and save it as `~/notes/.gideon/schema.yaml`. [The vault schema](docs/schema.md) explains every key.

### 2. Check it

```bash
gideon lint --vault ~/notes
```

```
invalid-status (error, 1)
  ideas/old-idea.md: status is missing; allowed: seed
similar-tags (warning, 1)
  (vault): tags 'Infra' (1 notes) and 'infra' (2 notes) look alike; map one to the other in tag_aliases if they mean the same
orphan (warning, 3)
  daily/2026-11-03.md: no other note links here
  daily/2026-11-04 - short.md: no other note links here
  ideas/old-idea.md: no other note links here
1 errors, 4 warnings
```

[Checking a vault](docs/lint.md) lists every rule.

### 3. Connect your AI client

Claude Code:

```bash
claude mcp add --scope user gideon -- uvx --from git+https://github.com/Shnrqpdr/gideon gideon serve --vault /absolute/path/to/notes
```

Claude Desktop, Cursor, and other clients that use a JSON config:

```json
{
  "mcpServers": {
    "gideon": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Shnrqpdr/gideon", "gideon", "serve", "--vault", "/absolute/path/to/notes"]
    }
  }
}
```

Then ask things like "what do my notes say about caching?" or "which notes break my vault's rules?". [MCP tools](docs/tools.md) describes what the agent can call.

## Develop

```bash
uv sync
uv run gideon --version
uv run ruff check && uv run ruff format --check
uv run pytest
```

See [docs/README.md](docs/README.md) for the rest of the documentation and [AGENTS.md](AGENTS.md) for how to contribute.

## License

[Apache-2.0](LICENSE)
