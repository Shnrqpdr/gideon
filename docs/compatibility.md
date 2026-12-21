# Compatibility

From 1.0.0, Gideon follows [semantic versioning](https://semver.org). Upgrading within 1.x does not break your schema file, your notes, or an agent or script that uses Gideon's tools.

## What stays stable in 1.x

- **The schema format, version 1.** Every key in [the schema](schema.md) keeps its name and meaning. A `.gideon/schema.yaml` that works with 1.0 works with every 1.x release.
- **MCP tools.** Tool names, argument names and types, and output fields keep their names and types. No argument that was optional becomes required. Read-only tools stay read-only.
- **MCP prompts.** Prompt names and arguments.
- **What Gideon writes into notes.** The frontmatter fields it sets, the `sources` citation format (`claude-memory:<project>/<file>`, `claude-session:<id>@<n>`), and the `.gideon/log.md` line format.
- **CLI commands and flags** listed in `gideon --help`.

## What can change in a minor release

- New tools, prompts, optional arguments, output fields, schema keys, and lint rules. A new lint rule can report findings in a vault that used to pass. Turn it off with `disabled_rules`.
- Tool descriptions and server instructions, which are improved as agents are evaluated.
- The wording of lint messages and errors. Match on `rule`, not on `message`.
- Search ranking and snippets.
- The index in the cache folder. It is rebuilt from your files whenever its format changes.

## When the schema format changes

A new schema format gets a new `version` number. Gideon keeps reading every older version, converting it in memory, and never rewrites your schema file without asking. An older Gideon that finds a newer version says so and asks you to upgrade, instead of guessing.

## How it is checked

`tests/test_contract.py` stores every tool's arguments, outputs, and annotations, every prompt's arguments, and the schema format, and fails when any of them changes. An additive change is accepted by regenerating that snapshot in the same pull request. Any other change waits for 2.0.
