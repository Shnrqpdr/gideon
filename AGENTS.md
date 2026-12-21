# AGENTS.md

Guidance for anyone, human or agent, changing Gideon.

## Commands

```bash
uv sync                                        # install runtime and dev dependencies
uv run gideon --version                        # run the CLI from source
uv run ruff check && uv run ruff format --check
uv run pytest
uv run python benchmarks/bench.py 10000 50000  # time sync, search, and lint on synthetic vaults
uv run python evals/run.py --runs 2            # score agents on realistic tasks; needs `claude`
```

## Layout

| Module | Role |
|---|---|
| `src/gideon/vault.py` | Read notes: frontmatter, title, tags, links; resolve links like Obsidian. |
| `src/gideon/schema.py` | Load `.gideon/schema.yaml` and infer one from an existing vault. |
| `src/gideon/init.py` | Templates for new vaults and `gideon init`. |
| `src/gideon/lint.py` | Check notes against the schema. |
| `src/gideon/write.py` | Write notes: create them by the folder rule, update them only at the version read, rename them with their links, refuse what breaks the schema. |
| `src/gideon/fix.py` | Propose fixes for lint findings as diffs and apply them through `update_note`. |
| `src/gideon/claude.py` | Read Claude Code memories and session transcripts, read-only, from listed files only. |
| `src/gideon/setup.py` | Add Gideon to the MCP config of Claude Code, Claude Desktop, Cursor, and VS Code. |
| `src/gideon/auth.py` | Static token and OAuth 2.1 sign-in for `gideon serve --http`; tokens stored hashed. |
| `src/gideon/index.py` | SQLite FTS5 index in the OS cache folder: search, listing, backlinks. |
| `src/gideon/server.py` | MCP server and its tools. |
| `evals/run.py` | Agent eval: realistic tasks on a synthetic vault, run through `claude -p`, scored on results, tool calls, and tokens. Results per release in `evals/results/`. |
| `benchmarks/bench.py` | Times sync, search, and lint on synthetic vaults of any size. |
| `src/gideon/cli.py` | `gideon` command: `init`, `schema infer`, `lint`, `fix`, `rename`, `setup`, `serve`. |

## Workflow

- Trunk-based: `main` is always releasable. Work on a short-lived branch, open a small pull request that a human can review in one sitting, and squash-merge it once CI passes. Pull requests run lint and tests on Linux only; the Windows/macOS/Linux matrix runs when a release is tagged.
- One logical change per pull request. Tests and docs ship with the code they cover.
- Decisions that shape the project go in `docs/adr/`. Read [ADR 0001](docs/adr/0001-architecture.md) before changing the architecture.

## Release

1. Bump `version` in `pyproject.toml` and `mcpb/manifest.json` (and run `uv lock`), run `uv run python evals/run.py --runs 2` and commit its `evals/results/<version>-<model>.json`, in a pull request, and merge it.
2. Tag `main` and push the tag: `git tag v0.2.0 && git push origin v0.2.0`.
3. `.github/workflows/release.yml` runs the checks on Windows, macOS, and Linux, refuses a tag that differs from the package version, builds the wheel and sdist, publishes them to PyPI as `gideon-kb` through trusted publishing (the `pypi` environment), and publishes a GitHub release with notes generated from the merged pull requests.

## Conventions

- Code style, docstrings, and tests follow the hewg standards `python-style`, `python-docstrings`, and `python-testing`.
- Code, tool descriptions, and docs are in English.
- The markdown files are the source of truth. Never add a feature that makes Gideon the only copy of user data.
- Gideon makes no network calls and calls no LLM.

## Privacy

This repository is public. Tests use small synthetic vaults built in `tmp_path`. Never commit content from a real vault, real session transcripts, or local paths. The `.hewg/` folder is gitignored because plans and research there can quote a real vault.
