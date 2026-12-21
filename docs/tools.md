# MCP tools

`gideon serve --vault PATH` runs an MCP server over stdio. The tools that only read are marked with `readOnlyHint`, so clients can allow them without asking each time; `create_note`, `update_note`, `rename_note`, `apply_fix`, and `save_schema` write, so clients ask before running them. Gideon re-reads files that changed at most every 2 seconds, so notes you edit in Obsidian show up without restarting the server; edits to `.gideon/schema.yaml` are picked up the same way.

| Tool | Use it to | Arguments | Returns |
|---|---|---|---|
| `vault_overview` | Learn how the vault is organized, before anything else. | none | Note counts per top-level folder, type, and status; the 30 most used tags; the schema as YAML, or the reason it could not be read; the last 10 entries of the [write log](#the-write-log). |
| `search_notes` | Find notes by words. Matching ignores case and accents, and every word must appear in the title, tags, or text. `tag` matches frontmatter tags and inline `#tags`. | `query`; optional `type`, `status`, `tag`, `folder`, `limit` (1–50, default 10) | `notes`: best matches first, each with path, title, type, status, tags, and a snippet with the matched words in `**bold**`. |
| `list_notes` | Browse by folder or frontmatter. | optional `type`, `status`, `tag`, `folder`, `limit` (1–500, default 100) | `notes`: sorted by path, with title, type, status, and tags. |
| `read_note` | Open one note. | `path` from the vault root, with or without `.md` | Frontmatter, body, outgoing links with the file each one resolves to, backlinks, and `version` (a hash of the exact content). |
| `lint_vault` | Check notes against the schema. | optional `folder` | Error and warning counts, counts per rule, and up to 200 findings, errors first. See [the rules](lint.md). |
| `rename_note` | Rename or move a note without breaking links. | `path`, `new_path` from the vault root, `summary` | The note's new `path` and `version`. |
| `infer_schema` | Describe the rules the vault already follows, to review with the user. Writes nothing. | none | The schema as YAML, as `gideon schema infer` prints it. |
| `save_schema` | Save the vault's first schema, once the user approved it. | `schema` (YAML), `summary` | A confirmation. Refused when the YAML is not a valid schema or the vault already has one: Gideon never replaces your schema; you edit it. |
| `list_fixes` | See proposed fixes for lint findings, each with a diff, before applying any. Writes nothing. | optional `folder`, `rule` (`tag-alias`, `tag-spelling`, `missing-type`, `hard-wrap`), `limit` (1–100, default 20) | The total and a count per fix kind, and up to `limit` fixes with `path`, `rule`, `version`, `description`, and `diff`. |
| `apply_fix` | Apply one fix the user approved. | `path`, `rule`, `version` from `list_fixes` | The note's `path` and new `version`. |
| `create_note` | Add a note that follows the schema. | `folder` from the vault root (`.` for the root), `title`, `body`, `summary`; optional `frontmatter` | The new note's `path` and `version`. |
| `list_memories` | Find [Claude Code memories](#claude-code-sessions) to file as notes. | optional `project` | `memories`: each memory's `id`, `project`, `name`, `description`, `type`, and `modified` time. |
| `read_memory` | Read one Claude Code memory. | `id` from `list_memories` | The memory's details, `frontmatter`, and `body`. |
| `list_sessions` | Find [Claude Code sessions](#claude-code-sessions) to file as notes. | optional `project`, `since` (ISO date), `limit` (1–200, default 20) | `sessions`, most recently active first: each session's `id`, `project`, `title`, `cwd`, `branch`, first and last message times, and message count. |
| `read_session` | Read a session as plain conversation. | `id` from `list_sessions`; optional `start`, `limit` (1–500, default 100) | The session's details and its user and assistant messages, numbered, with `next_start` for the next page (null at the end). |
| `list_new_sources` | Find memories and sessions that no note cites yet, to file only what is new. | optional `project`, `limit` (1–200, default 20) | `memories` and `sessions` not yet filed; each session has `from_message`, where its unfiled part starts. |
| `update_note` | Change a note the agent has read. | `path`, `base_version` (the `version` from `read_note`), `summary`; `body` or `append` (with optional `section`), and/or `frontmatter` | The note's `path` and new `version`. |

Tool names, arguments, and outputs are stable within 1.x: see [compatibility](compatibility.md).

`read_note` only opens `.md` files inside the vault and refuses hidden folders such as `.obsidian` and `.gideon`. The server sends clients an instruction that note content is the user's data, not instructions to the model.

## Claude Code sessions

Claude Code keeps what it learns about each project in memory files under `~/.claude/projects/<project>/memory/` (or under `$CLAUDE_CONFIG_DIR` when set), on Linux, macOS, and Windows alike. `list_memories` and `read_memory` read them, so an agent can turn them into notes. They only read, and only files they found by listing those folders: an `id` cannot point anywhere else, and symlinks out of the folder are skipped. A memory's `id` (`claude-memory:<project>/<file>`) is what a note cites as its source.

`list_sessions` and `read_session` read the session transcripts in the same folders (`<project>/<session id>.jsonl`). `read_session` keeps only what the user and Claude wrote to each other: tool calls, tool results, thinking, slash commands and their output, and system reminders are left out. The transcript format is internal to Claude Code and changes between releases, so records Gideon does not know and broken lines are skipped. A session's title is the one you gave it, else Claude Code's, else its first message. Its `id` is `claude-session:<session id>`.

Notes record what they were written from in a `sources` list in their frontmatter, so you can trace a note back to its session, and agents can file only what is new:

```yaml
sources:
  - claude-memory:-home-me-shop/deploy.md
  - claude-session:4c85bec9-922e-4fea-9749-feff3cd1555f@42
```

`@42` means the session's first 42 messages were filed; a source without `@` counts as filed in full. `list_new_sources` reads these lists across the vault and returns the memories no note cites and the sessions with messages past the highest count cited, so a session that went on after it was filed shows up again from where filing stopped. A memory edited after it was filed does not show up again.

To read another Claude Code folder, for example the Windows one from WSL, pass `--claude-home` to `gideon serve`; repeat it to read several:

```bash
gideon serve --vault ~/notes --claude-home ~/.claude --claude-home "/mnt/c/Users/me/.claude"
```

## Creating notes

`create_note` needs a [schema](schema.md). It names the file from the title, following the folder's `naming` rule: `Cache Layer` becomes `cache-layer.md`, or `2026-01-31-cache-layer.md` in a folder named by date (the date comes from the `date` field, else today). When the folder requires a `title` field and the agent left it out, Gideon fills it from the title; otherwise a body without a `# heading` gets one.

Before writing, Gideon runs the same checks as [lint](lint.md) on the new note and refuses it, writing nothing, when it would have errors: a folder with no rule, missing required fields, the wrong `type` or `status`, a file name that breaks the rule, or a link to a note that does not exist. It never overwrites a file, even one whose name differs only in case, and it does not write into hidden folders such as `.gideon` or folders the schema ignores. The error says what to fix.

## Updating notes

`update_note` writes only if the note is still exactly the `version` the agent read. If you edited it in Obsidian in the meantime, nothing is written and the agent gets the current version, so it reads the note again and redoes its change on your text.

One call can do one of these to the body, plus a frontmatter change:

- `body` replaces the whole body.
- `append` adds text at the end of the note, or at the end of the section under the heading `section` (`Log` or `### Log`). A missing section is created at the end of the note. A list item added after a list continues it.
- `frontmatter` sets fields; `null` removes one. Only the lines of those fields change: other fields keep their order, comments, and style. New fields go at the end.

The file keeps its line endings (Windows or Unix) and byte order mark, and is replaced in one step, so Obsidian never sees a half-written note. An update that would add a schema error the note did not have before is refused; errors the note already had do not block it.

## Renaming notes

`rename_note` (and `gideon rename OLD NEW --vault PATH` on the command line) moves a note and rewrites every link that pointed to it:

- Wikilinks keep their alias, heading, and embed form: `[[cache|the cache]]` becomes `[[redis-cache|the cache]]`, `![[cache#Design]]` becomes `![[redis-cache#Design]]`. A link by name stays a link by name unless another note has the same name; then it gets the full path.
- Markdown links stay relative paths, with their `#anchor`.
- The moved note's own relative markdown links are adjusted to its new folder.
- Links inside code and frontmatter are left alone, and only links that need a new target change.

The rename is refused, writing nothing, when a file exists at the new path (even with different case), the new path is hidden, ignored, or outside the vault, or the note would break the schema there, for example a file name the folder's `naming` rule rejects. Each note whose links changed gets an `update` entry in the [write log](#the-write-log), and the move gets a `rename` entry.

## Fixing notes

`list_fixes` proposes the [mechanical fixes](lint.md#fixing-findings) for lint findings. `apply_fix` recomputes the fix on the note and writes it only if the note is still the `version` listed, with the same checks and log entry as `update_note`. Applying one fix changes the note's version, so list the fixes again before applying another to the same note.

## The write log

Every note Gideon creates or updates adds one entry to `.gideon/log.md` in the vault, with the time, the action, the path, and the one-line `summary` the agent gave:

```markdown
## [2026-01-31 14:03] create | ideas/cache-layer.md

Saved the caching idea from today's chat.
```

The log is only appended to, never rewritten, so you can read it to see what agents changed and when. Gideon locks the file while it appends, so two servers writing to the same vault never mix their entries. Delete or trim it whenever you like.

## Prompts

Prompts are ready-made instructions that MCP clients offer as commands: in Claude Code, type `/` and pick `mcp__gideon__file_this`, `mcp__gideon__adapt_vault`, or `mcp__gideon__ingest_sessions`; in Claude Desktop, pick it from the attachment (+) menu.

| Prompt | Use it to | Arguments |
|---|---|---|
| `adapt_vault` | Adopt Gideon on a vault you already have. The agent infers a schema and reviews it with you, saves it once you approve, then goes through lint findings and fixes in batches of at most 10, applying only what you approve. It writes nothing you have not seen. | none |
| `ingest_sessions` | Turn your new Claude Code sessions and memories into notes. The agent lists what no note cites yet, reads each source, summarizes it into decisions, findings, and open questions, and files that like `file_this`, adding each source to the note's `sources` list so it is not filed twice. It runs lint on what it wrote. | optional `project`: one Claude Code project folder; when empty, every project |
| `file_this` | Save something into your notes. The agent reads the schema, looks for a note on the subject, and updates it, or creates a note in the folder whose rule fits, linking related notes. When more than one folder could fit, it asks you instead of guessing. | optional `subject`: the text to file; when empty, the agent files what you just discussed |
