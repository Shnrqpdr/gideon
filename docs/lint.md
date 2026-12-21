# Checking a vault

`gideon lint` checks every note against the vault's [schema](schema.md) and reports what does not fit. It only reads; it never changes a note.

```bash
gideon lint --vault ~/notes
gideon lint --vault ~/notes --format json   # for scripts and agents
```

The text report groups findings by rule and ends with a count:

```
bad-filename (error, 1)
  daily/2026-08-24 - short.md: file name should look like 2026-01-31.md or 2026-01-31-topic.md
orphan (warning, 2)
  ideas/old-idea.md: no other note links here
  ...
1 errors, 2 warnings
```

The exit code is `0` with no errors, `1` when there is at least one error, and `2` when the schema is missing or invalid.

## Rules

| Rule | Severity | Reported when |
|---|---|---|
| `unknown-folder` | error | No folder rule in the schema covers the note's folder. |
| `invalid-frontmatter` | error | The frontmatter is not valid YAML, has no closing `---`, or uses YAML aliases. |
| `missing-frontmatter` | error | The folder requires fields but the note has no frontmatter. |
| `missing-field` | error | A required field is absent or empty. |
| `type-mismatch` | error | The `type` field differs from the folder's `type`. |
| `invalid-status` | error | The folder lists allowed statuses and the note's `status` is missing or not one of them. |
| `bad-filename` | error | The file name does not follow the folder's `naming` pattern. |
| `broken-link` | error | A wikilink or relative markdown link points to no file in the vault. |
| `tag-alias` | warning | The note uses a tag that `tag_aliases` says to replace. |
| `similar-tags` | warning | Two tags look like spellings of the same thing (`governance` and `governanca`). |
| `orphan` | warning | No other note or entry file links to the note. |
| `hard-wrap` | warning | Paragraphs are broken across lines mid-sentence at least 3 times, which fragments text outside Obsidian's soft wrap. |

Files in `raw` folders skip every rule: source material stays as it was imported. Entry files such as `README.md` skip the structure rules but are still checked for broken links and hard wraps. Turn a rule off with `disabled_rules` in the schema.

## Fixing findings

Some findings have a mechanical fix. `gideon fix` shows each one as a diff and writes nothing; add `--apply` to write them:

```bash
gideon fix --vault ~/notes                    # dry run: print the diffs
gideon fix --vault ~/notes --apply            # write every fix
gideon fix --vault ~/notes --rule hard-wrap   # only one kind
```

| Fix | Removes | What it changes |
|---|---|---|
| `tag-alias` | `tag-alias` | Replaces each tag listed in `tag_aliases` with the tag to use. |
| `tag-spelling` | `similar-tags` | Gives tags that differ only in case, accents, or punctuation (`Infra`, `infra`) the spelling most notes use. Tags that only look alike are left to you: map them in `tag_aliases`. |
| `missing-type` | `missing-field` | Sets `type` from the folder rule on notes that have none. |
| `hard-wrap` | `hard-wrap` | Joins paragraphs broken mid-sentence back into one line each. |

Tag fixes change only the frontmatter `tags`. Lint also reports inline `#tags` in the body, but you fix those by hand.

Fixes go through the same path as an agent's `update_note`: the note is written only if it has not changed since the fix was computed, other frontmatter lines keep their formatting, a fix that would add a schema error is refused, and every write is logged in `.gideon/log.md`. Agents get the same fixes through the `list_fixes` and `apply_fix` [tools](tools.md).
