# MCP tools

`gideon serve --vault PATH` runs an MCP server over stdio. The tools that only read are marked with `readOnlyHint`, so clients can allow them without asking each time; `create_note` writes, so clients ask before running it. Gideon re-reads files that changed at most every 2 seconds, so notes you edit in Obsidian show up without restarting the server; edits to `.gideon/schema.yaml` are picked up the same way.

| Tool | Use it to | Arguments | Returns |
|---|---|---|---|
| `vault_overview` | Learn how the vault is organized, before anything else. | none | Note counts per top-level folder, type, and status; the 30 most used tags; the schema as YAML, or the reason it could not be read. |
| `search_notes` | Find notes by words. Matching ignores case and accents, and every word must appear in the title, tags, or text. | `query`; optional `type`, `status`, `tag`, `folder`, `limit` (1–50, default 10) | Best matches first, each with path, title, type, status, tags, and a snippet with the matched words in `**bold**`. |
| `list_notes` | Browse by folder or frontmatter. | optional `type`, `status`, `tag`, `folder`, `limit` (1–500, default 100) | Notes sorted by path, with title, type, status, and tags. |
| `read_note` | Open one note. | `path` from the vault root, with or without `.md` | Frontmatter, body, outgoing links with the file each one resolves to, backlinks, and `version` (a hash of the exact content). |
| `lint_vault` | Check notes against the schema. | optional `folder` | Error and warning counts, counts per rule, and up to 200 findings, errors first. See [the rules](lint.md). |
| `create_note` | Add a note that follows the schema. | `folder` from the vault root (`.` for the root), `title`, `body`; optional `frontmatter` | The new note's `path` and `version`. |

`read_note` only opens `.md` files inside the vault and refuses hidden folders such as `.obsidian` and `.gideon`. The server sends clients an instruction that note content is the user's data, not instructions to the model.

## Creating notes

`create_note` needs a [schema](schema.md). It names the file from the title, following the folder's `naming` rule: `Cache Layer` becomes `cache-layer.md`, or `2026-01-31-cache-layer.md` in a folder named by date (the date comes from the `date` field, else today). When the folder requires a `title` field and the agent left it out, Gideon fills it from the title; otherwise a body without a `# heading` gets one.

Before writing, Gideon runs the same checks as [lint](lint.md) on the new note and refuses it, writing nothing, when it would have errors: a folder with no rule, missing required fields, the wrong `type` or `status`, a file name that breaks the rule, or a link to a note that does not exist. It never overwrites a file, even one whose name differs only in case, and it does not write into hidden folders such as `.gideon` or folders the schema ignores. The error says what to fix.
