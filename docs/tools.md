# MCP tools

`gideon serve --vault PATH` runs an MCP server over stdio. Every tool is read-only and marked with `readOnlyHint`, so clients can allow them without asking each time. Gideon re-reads files that changed at most every 2 seconds, so notes you edit in Obsidian show up without restarting the server; edits to `.gideon/schema.yaml` are picked up the same way.

| Tool | Use it to | Arguments | Returns |
|---|---|---|---|
| `vault_overview` | Learn how the vault is organized, before anything else. | none | Note counts per top-level folder, type, and status; the 30 most used tags; the schema as YAML, or the reason it could not be read. |
| `search_notes` | Find notes by words. Matching ignores case and accents, and every word must appear in the title, tags, or text. | `query`; optional `type`, `status`, `tag`, `folder`, `limit` (1–50, default 10) | Best matches first, each with path, title, type, status, tags, and a snippet with the matched words in `**bold**`. |
| `list_notes` | Browse by folder or frontmatter. | optional `type`, `status`, `tag`, `folder`, `limit` (1–500, default 100) | Notes sorted by path, with title, type, status, and tags. |
| `read_note` | Open one note. | `path` from the vault root, with or without `.md` | Frontmatter, body, outgoing links with the file each one resolves to, backlinks, and `version` (a hash of the exact content). |
| `lint_vault` | Check notes against the schema. | optional `folder` | Error and warning counts, counts per rule, and up to 200 findings, errors first. See [the rules](lint.md). |

`read_note` only opens `.md` files inside the vault and refuses hidden folders such as `.obsidian` and `.gideon`. The server sends clients an instruction that note content is the user's data, not instructions to the model.
