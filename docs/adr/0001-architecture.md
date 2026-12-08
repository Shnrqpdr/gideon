# ADR 0001: Architecture of Gideon

Date: 2026-12-07
Status: accepted

## Context

People keep knowledge bases as folders of markdown notes, often edited in Obsidian, and increasingly ask AI agents to search, file, and tidy them. The rules that keep such a vault coherent (which folder holds what, file naming, required frontmatter, tag vocabulary) usually live only in prose: a README or an agent prompt. Nothing checks them, so they drift. Gideon makes those rules explicit and checkable, and exposes the vault to agents through MCP.

Gideon is meant for non-developers too, so installation and configuration must be simple on Windows, macOS, and Linux.

## Decisions

| Topic | Decision | Why |
|---|---|---|
| Language | Python, packaged with uv, using the official MCP Python SDK. | MCP Bundles of type `uv` let Claude Desktop install Python and dependencies for the user; other clients run `uvx gideon-kb`. Parsing notes and SQLite are short in Python. |
| Package name | `gideon-kb` on PyPI; the command and import name are `gideon`. | `gideon` is taken on PyPI. |
| Source of truth | The markdown files. Everything else is derived and can be rebuilt. | Users keep editing notes in Obsidian or any editor; Gideon must never be the only place data lives. |
| Schema | `.gideon/schema.yaml` at the vault root. | One machine-readable contract that both Gideon and agents read, instead of rules repeated in prose. |
| Index | SQLite with FTS5, stored in the operating system's cache directory, one database per vault. The tokenizer ignores accents. | A SQLite file inside a synced folder (Obsidian Sync, iCloud, OneDrive) gets corrupted or duplicated. Ignoring accents matters for non-English vaults. |
| LLM in the server | None. Gideon only runs deterministic operations: index, search, read, check, and (later) write. The client's model does classification and summarizing. | Users need no API key, and every Gideon result is reproducible. |
| Changes to existing notes | Proposed first, applied only on request, and conditional on the version the agent read. | An agent must never overwrite an edit the user made in Obsidian in the meantime. |
| Transport | stdio first. Since v0.6.0 also Streamable HTTP, read-only by default, behind a static token or OAuth 2.1. | Local use is the first target. |
| Network | Gideon makes no network calls. | Vaults often hold private or work data. |
| Language of the project | Code, tool descriptions, and docs in English. Each vault's content and schema stay in the user's language. | Reach, and models follow English tool descriptions best. |

## Consequences

- Nothing runs unattended in v1: consolidation or periodic clean-up needs an agent session.
- Search is lexical. Semantic (vector) search can be added if lexical search fails on real questions.
- The schema lives in a hidden folder, so users edit it through Gideon or a text editor, not inside Obsidian.
