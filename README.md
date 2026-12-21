<p align="center">
  <img src="docs/assets/gideon.jpg" alt="Gideon Ofnir, the All-Knowing, bent over his books by candlelight in the Roundtable Hold library" width="720">
  <br>
  <sub>Gideon Ofnir, the All-Knowing. Screenshot from <i>Elden Ring</i>, © FromSoftware / Bandai Namco, not covered by this project's license.</sub>
</p>

<h1 align="center">Gideon</h1>

<p align="center">
  Keep your markdown knowledge base in order, and let your AI agent use it.
</p>

<p align="center">
  <a href="https://github.com/Shnrqpdr/gideon/releases"><img src="https://img.shields.io/github/v/release/Shnrqpdr/gideon" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0"></a>
</p>

<p align="center">English · <a href="README.pt-BR.md">Português</a></p>

Gideon is an [MCP](https://modelcontextprotocol.io) server that runs on your computer and looks after a folder of markdown notes: an Obsidian vault, a docs folder, a second brain. Your AI client (Claude, ChatGPT, Cursor, Copilot) does the thinking. Gideon gives it fast search, complete reads, and a checker that knows your vault's rules.

**Not a developer?** Follow the [no-terminal guide](docs/guide.md): install through Claude Desktop with a double-click and start asking.

## Why

Every knowledge base has rules: ideas go in one folder, meeting notes are named by date, every note has a `type` and some tags. Those rules usually live in a README or in an agent prompt, where nothing checks them, so they drift. A folder appears that no rule mentions, the same tag gets two spellings, links break when a note is renamed.

Gideon writes the rules down as a schema (`.gideon/schema.yaml`), infers the first version from the vault you already have, and checks every note against it. Agents get the same view through MCP, so they search, read, and file notes the way you would.

## What it does

- **Search** notes by words, ignoring case and accents, and filter by folder, type, status, or tag.
- **Read** a note with its frontmatter, the files its links point to, and the notes that link back to it.
- **Start** a new vault from a template, or **describe** your vault's existing conventions as a schema you can review and edit.
- **Check** the vault against that schema: required frontmatter, allowed `type` and `status` per folder, file naming, broken links, orphan notes, near-duplicate tags, paragraphs broken mid-sentence.
- **Fix** what lint finds when the fix is mechanical: aliased or misspelled tags, a missing `type`, hard-wrapped paragraphs. You see a diff before anything is written.
- **Create** notes that follow the schema: Gideon names the file and refuses a note that would break the rules. It never overwrites an existing file.
- **Update** notes without losing your edits: an agent's change is written only if the note is still the version it read.
- **Rename** or move notes and rewrite every link to them, so nothing breaks.
- **Log** every write in `.gideon/log.md`, so you can see what agents changed and why.

```mermaid
flowchart LR
    editor["Obsidian or any editor"] -- edits --> vault[("Vault: *.md files<br/>+ .gideon/schema.yaml")]
    gideon["Gideon"] -- reads and writes --> vault
    gideon -- keeps --> index[("Search index<br/>in your cache folder")]
    client["AI client<br/>(Claude, ChatGPT, Cursor...)"] -- MCP --> gideon
```

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python for you. Gideon is on PyPI as `gideon-kb`:

```bash
uvx gideon-kb --version
```

```
gideon 0.1.0
```

To keep the commands below short, make an alias:

```bash
alias gideon='uvx gideon-kb'
```

### 1. Describe your vault

No vault yet? `gideon init ~/notes --template para` starts one; [the templates](docs/schema.md#start-a-new-vault-from-a-template) are `minimal`, `para`, and `llm-wiki`. Then skip to step 2.

For a vault you already have:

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

Fix what is wrong and save it as `~/notes/.gideon/schema.yaml`. [The vault schema](docs/schema.md) explains every key.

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

[Checking a vault](docs/lint.md) lists every rule. `gideon fix --vault ~/notes` shows the fixes it can make as diffs, and `--apply` writes them.

### 3. Connect your AI client

Claude Desktop: download `gideon-<version>.mcpb` from the [latest release](https://github.com/Shnrqpdr/gideon/releases/latest), double-click it, and pick your vault folder. No terminal needed.

Claude Code, Cursor, VS Code, and Claude Desktop in one step:

```bash
gideon setup --vault ~/notes
```

It finds which of these clients are installed, shows the `gideon` entry it will add to each config, and writes it when you confirm. Other servers in those configs are kept, and running it again changes nothing.

Or by hand, for Claude Code:

```bash
claude mcp add --scope user gideon -- uvx gideon-kb serve --vault /absolute/path/to/notes
```

Other clients with a JSON config:

```json
{
  "mcpServers": {
    "gideon": {
      "command": "uvx",
      "args": ["gideon-kb", "serve", "--vault", "/absolute/path/to/notes"]
    }
  }
}
```

Clients that cannot start a local process, such as the Claude web and mobile apps, can reach the vault over HTTP with a token or OAuth sign-in: see [Remote access](docs/remote.md).

To adopt Gideon on a vault you already have, run the `adapt_vault` prompt (`/mcp__gideon__adapt_vault` in Claude Code): the agent proposes a schema, saves it when you approve, and walks you through the fixes. Then ask things like "what do my notes say about caching?" or "which notes break my vault's rules?".

## Tools

| Tool | What the agent gets |
|---|---|
| `vault_overview` | The schema and note counts per folder, type, status, and tag. Agents call it first. |
| `search_notes` | Notes containing every word of a query, best first, with a snippet. |
| `list_notes` | Notes by folder, type, status, or tag. |
| `read_note` | One note with frontmatter, resolved links, backlinks, and a content hash. |
| `lint_vault` | Schema problems, counted per rule. |
| `create_note`, `update_note`, `rename_note` | Writes that follow the schema and never overwrite your edits or break links. |
| `list_fixes`, `apply_fix` | Fixes for lint findings, as diffs, and a way to apply the ones you approve. |

Details are in [MCP tools](docs/tools.md). Notes you edit while the server runs show up within two seconds, and so do schema changes.

## Your data

- Your notes stay plain markdown files. Gideon is never the only copy of anything.
- Gideon calls no AI model and makes no network calls. It listens on the network only when you run `gideon serve --http`, read-only and behind a token.
- The search index lives in your user cache folder, readable only by you, never inside the vault. Synced folders and SQLite files don't mix.
- Agents can only read `.md` files inside the vault. Hidden folders and the folders you list under `ignore` are out of reach.

## Roadmap

Gideon reached 1.0 through these releases, tracked in the [v1.0.0 release milestone](https://github.com/Shnrqpdr/gideon/milestone/1). From 1.0, upgrades within 1.x keep your schema and your agents working: see [compatibility](docs/compatibility.md).

| Release | Focus |
|---|---|
| v0.2.0 | **Write notes:** create and update notes that follow the schema, without overwriting edits made in Obsidian meanwhile. |
| v0.3.0 | **Adapt vaults:** fix what lint finds, rename notes without breaking links, start a new vault from a template. |
| v0.4.0 | **Ingest agent sessions:** turn Claude Code memories and session transcripts into notes. |
| v0.5.0 | **One-click install:** PyPI, a Claude Desktop bundle, and automatic client setup. |
| v0.6.0 | **Remote access:** serve the vault over HTTP with authentication. |
| v1.0.0 | **Stable:** frozen schema format and tool contracts, agent evals, large vaults, docs for non-developers. |

## Documentation

[docs/README.md](docs/README.md) lists every page.

## Develop

```bash
uv sync
uv run ruff check && uv run ruff format --check
uv run pytest
```

[AGENTS.md](AGENTS.md) covers the workflow and conventions, and [ADR 0001](docs/adr/0001-architecture.md) explains the architecture.

## License

[Apache-2.0](LICENSE)
