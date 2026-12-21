# The vault schema

The schema is the contract your vault follows: which folders hold which kind of note, how files are named, and which frontmatter fields are required. Gideon reads it from `.gideon/schema.yaml` at the vault root.

## Start from your vault as it is

You do not have to write the schema by hand. Gideon can describe the conventions your vault already follows:

```bash
gideon schema infer --vault ~/notes > schema.yaml
```

Review the result, adjust what is wrong, then move it to `~/notes/.gideon/schema.yaml`. Inference looks at habits shared by most notes: a folder where most notes have `type: idea` gets `type: idea` as its rule, and a field present in at least 80% of notes becomes required.

## Start a new vault from a template

No vault yet? `gideon init` writes a schema, its folders, and a short README that explains them:

```bash
gideon init ~/notes --template para
```

| Template | Use it when | Folders |
|---|---|---|
| `minimal` (default) | You want to start small and add rules as habits form. Notes need `tags`. | `notes/` (kebab-case names) |
| `para` | You organize work and life by the PARA method. Notes need `tags`. | `inbox/` (no rules), `projects/` (`type: project`, `status` active, paused, or done), `areas/` (`type: area`), `resources/` (`type: resource`), `archive/` |
| `llm-wiki` | An agent reads sources you collect and writes a linked wiki from them. Notes need `title`, `tags`, and `sources`. | `raw/` (sources as imported, exempt from rules), `wiki/` (kebab-case names); `index.md` at the root is an entry file |

`gideon init` never overwrites an existing `.gideon/schema.yaml` or `README.md`, and keeps folders that exist. A fresh vault passes `gideon lint`. The schema is yours to edit from there.

## Format

```yaml
version: 1
required_fields: [title, date, tags, type]   # default for every folder
folders:
  ideas:
    type: idea                     # expected value of the `type` field
    status: [seed, active, done]   # allowed values; makes `status` required
    naming: slug                   # slug, date, or any
  daily:
    required_fields: []            # notes here need no frontmatter
    naming: date
  projects/acme/ideas:             # a subfolder can have its own rule
    type: idea
  .:                               # the vault root
    required_fields: []
raw: [sources]                     # source material: exempt from note rules
ignore: [archive/2019]             # folders Gideon skips entirely
entry_files: [README.md, AGENTS.md]
tag_aliases:
  governanca: governance           # use the tag on the right instead
disabled_rules: [hard-wrap]
```

| Key | Meaning |
|---|---|
| `required_fields` | Frontmatter fields every note needs, unless its folder overrides them. |
| `folders` | Rules per folder, keyed by path from the vault root. A rule also covers subfolders; the deepest matching folder wins. Notes outside every listed folder are reported as `unknown-folder`. |
| `folders.<path>.type` | The value the `type` field must have in that folder. |
| `folders.<path>.status` | Allowed values of `status`. When set, every note there needs a `status`. |
| `folders.<path>.required_fields` | Replaces the default `required_fields` for that folder. |
| `folders.<path>.naming` | `slug`: lowercase words joined by hyphens (`my-note.md`). `date`: `YYYY-MM-DD.md`, optionally followed by a slug (`2026-01-31-kickoff.md`). `any`: no check. |
| `raw` | Folders of source material such as transcripts or imports. Their files are kept as they are and skip the note rules. |
| `ignore` | Folders Gideon does not read at all. |
| `entry_files` | File names that are entry points rather than notes, such as `README.md`. They skip the note rules. |
| `tag_aliases` | Tags to replace, mapped to the tag to use instead. |
| `disabled_rules` | Checks to skip. |

In `raw` and `ignore`, a plain name such as `sources` matches a folder with that name at any depth; a path with a `/`, such as `archive/2019`, matches only that folder. Hidden folders such as `.obsidian` are always skipped.

A note's tags are its frontmatter `tags` plus the `#tags` written in its body, as in Obsidian: `#tag` or `#nested/tag` after a space or at the start of a line, with at least one non-digit. Tags inside code, links, and URLs are not read. Search filters, lint, and the overview use both kinds.

`version` is the format of the file. Gideon 1.x reads version 1; see [compatibility](compatibility.md) for what happens when the format changes.

A misspelled key is an error, not something Gideon silently ignores: `stauts: [seed]` under a folder is reported as `folders.ideas.stauts: Extra inputs are not permitted`.
