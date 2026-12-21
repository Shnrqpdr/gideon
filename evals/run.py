"""Run realistic agent tasks against Gideon and score them.

Each task builds a synthetic vault (and a synthetic Claude Code folder), asks a model to do
something through Gideon's MCP tools only, then checks the vault and the answer. The model
runs through the Claude Code CLI in print mode, so the eval needs `claude` on the PATH and
signed in. With ANTHROPIC_API_KEY set it runs `claude --bare`, which also skips your own
CLAUDE.md files, hooks, and plugins; without it they are loaded and add tokens.

    uv run python evals/run.py                  # every task, results in evals/results/
    uv run python evals/run.py --task find --model opus --runs 3
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from gideon import __version__
from gideon.lint import lint_vault
from gideon.schema import load_schema
from gideon.vault import iter_notes

HERE = Path(__file__).parent
SCHEMA = """\
version: 1
required_fields: [type, tags]
folders:
  ideas: {type: idea, status: [seed, active, done], naming: slug}
  projects: {type: project, status: [active, paused, done], naming: slug}
  meetings: {type: meeting, naming: date}
  .: {required_fields: []}
tag_aliases: {k8s: kubernetes}
"""
NOTES = {
    "README.md": "# Team notes\n\nIdeas, projects, and meeting notes.\n",
    "projects/event-store.md": (
        "---\ntype: project\nstatus: active\ntags: [storage]\n---\n# Event store\n\n"
        "We store domain events for replay and audit. See [[2026-03-02-storage-review]].\n"
    ),
    "meetings/2026-03-02-storage-review.md": (
        "---\ntype: meeting\ntags: [storage]\n---\n# Storage review\n\n"
        "Compared DynamoDB, Cassandra, and PostgreSQL for [[event-store]]. Decision: "
        "PostgreSQL with an append-only table, because the team already runs it and the "
        "volume stays under 1k events per second.\n"
    ),
    "ideas/cache-layer.md": (
        "---\ntype: idea\nstatus: seed\ntags: [k8s, perf]\n---\n# Cache layer\n\n"
        "Put Redis in front of the catalog API. Related: [[event-store]].\n"
    ),
    "ideas/rate-limits.md": (
        "---\nstatus: active\ntags: [Perf]\n---\n# Rate limits\n\n"
        "Token bucket per client, enforced at the gateway. Related: [[cache-layer]].\n"
    ),
    "ideas/feature-flags.md": (
        "---\ntype: idea\nstatus: done\ntags: [perf, release]\n---\n# Feature flags\n\n"
        "Ship dark, turn on per tenant. Related: [[rate-limits]].\n"
    ),
}
MEMORY = (
    "---\nname: deploy-freeze\ndescription: No deploys on Fridays\nmetadata:\n  type: project\n"
    "---\nThe team agreed on 2026-03-10 to freeze deploys on Fridays after two weekend "
    "incidents. Hotfixes still go out, with a second reviewer.\n"
)


@dataclass
class Task:
    """One thing an agent is asked to do, and how to tell it did it right."""

    name: str
    prompt: str
    check: Callable[[Path, str], list[str]]


def _notes(vault: Path) -> dict[str, object]:
    return {n.path: n for n in iter_notes(vault)}


def _errors(vault: Path, paths: list[str]) -> list[str]:
    """Report the schema errors in the given notes, the ones the agent wrote."""
    return [
        f"lint {f.rule} in {f.path}"
        for f in lint_vault(vault, load_schema(vault))
        if f.severity == "error" and f.path in paths
    ]


def check_find(vault: Path, answer: str) -> list[str]:
    """The answer names the database and the note where it was decided."""
    problems = []
    if "postgres" not in answer.lower():
        problems.append("answer does not name PostgreSQL")
    if "2026-03-02-storage-review" not in answer:
        problems.append("answer does not cite the meeting note")
    return problems


def check_file(vault: Path, answer: str) -> list[str]:
    """A schema-valid note in ideas/ records the decision and links the related note."""
    new = [n for p, n in _notes(vault).items() if p not in NOTES and "kafka" in n.body.lower()]
    if not new:
        return ["no new note mentions Kafka"]
    problems = [] if new[0].path.startswith("ideas/") else [f"filed in {new[0].path}"]
    if not any("event-store" in link for link in new[0].links):
        problems.append("new note does not link [[event-store]]")
    return problems + _errors(vault, [new[0].path])


def check_fix(vault: Path, answer: str) -> list[str]:
    """Every mechanical finding is fixed, and nothing else changed."""
    left = {
        f.rule
        for f in lint_vault(vault, load_schema(vault))
        if f.rule in ("tag-alias", "similar-tags", "missing-field")
    }
    notes = _notes(vault)
    problems = [f"{rule} still reported" for rule in sorted(left)]
    if "Token bucket per client" not in notes["ideas/rate-limits.md"].body:
        problems.append("the body of rate-limits.md changed")
    return problems


def check_ingest(vault: Path, answer: str) -> list[str]:
    """A note captures the memory and cites it in `sources`."""
    citing = [
        n
        for n in _notes(vault).values()
        if any("deploy-freeze" in str(s) for s in (n.frontmatter or {}).get("sources") or [])
    ]
    if not citing:
        return ["no note cites the memory in sources"]
    problems = [] if "friday" in citing[0].body.lower() else ["note does not mention Fridays"]
    return problems + _errors(vault, [citing[0].path])


TASKS = [
    Task(
        "find",
        "Which database did we pick for the event store, and why? Cite the note where it "
        "was decided, by path.",
        check_find,
    ),
    Task(
        "file",
        "File this into my notes as a new idea: we want to use Kafka as the event bus "
        "between the catalog and billing services, fed from the event store. Link it to "
        "the related notes.",
        check_file,
    ),
    Task(
        "fix",
        "Lint my vault and apply every fix Gideon proposes; I approve them all in advance. "
        "Do not change anything else.",
        check_fix,
    ),
    Task(
        "ingest",
        "File my Claude Code memories that are not in the vault yet into notes, citing "
        "each one as a source. Put a team decision in ideas/.",
        check_ingest,
    ),
]


def build(root: Path) -> tuple[Path, Path]:
    """Write the sample vault and Claude Code folder, and return their paths."""
    vault, home = root / "vault", root / "claude"
    for rel, text in {".gideon/schema.yaml": SCHEMA, **NOTES}.items():
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault / rel).write_text(text)
    memory = home / "projects/-work-platform/memory/deploy-freeze.md"
    memory.parent.mkdir(parents=True)
    memory.write_text(MEMORY)
    return vault, home


def run_agent(prompt: str, vault: Path, home: Path, model: str, workdir: Path) -> dict:
    """Run the model on one prompt with only Gideon's tools; return its answer and usage."""
    gideon = shutil.which("gideon") or sys.executable
    args = [] if gideon != sys.executable else ["-m", "gideon"]
    config = {
        "mcpServers": {
            "gideon": {
                "command": gideon,
                "args": [*args, "serve", "--vault", str(vault), "--claude-home", str(home)],
                "env": {"GIDEON_CACHE_DIR": str(workdir / "cache")},
            }
        }
    }
    command = [
        "claude",
        "-p",
        prompt,
        *(["--bare"] if os.environ.get("ANTHROPIC_API_KEY") else []),
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--verbose",
        "--strict-mcp-config",
        "--mcp-config",
        json.dumps(config),
        "--tools",
        "",
        "--allowedTools",
        "mcp__gideon",
        "--settings",
        json.dumps({"disableAllHooks": True}),
        "--no-session-persistence",
    ]
    done = subprocess.run(
        command, cwd=workdir, capture_output=True, text=True, timeout=600, check=False
    )
    calls, result = [], {}
    for line in done.stdout.splitlines():
        event = json.loads(line) if line.startswith("{") else {}
        if event.get("type") == "assistant":
            calls += [
                {"tool": c["name"].removeprefix("mcp__gideon__"), "input": c.get("input")}
                for c in event["message"]["content"]
                if c.get("type") == "tool_use"
            ]
        elif event.get("type") == "result":
            result = event
    if not result:
        raise RuntimeError(f"claude failed: {done.stderr.strip() or done.stdout[-500:]}")
    usage = result.get("usage", {})
    return {
        "answer": result.get("result", ""),
        "tool_calls": calls,
        "input_tokens": usage.get("input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "cost_usd": result.get("total_cost_usd"),
    }


@dataclass
class Outcome:
    """The score of one run of one task."""

    task: str
    passed: bool
    problems: list[str]
    tool_calls: list[dict]
    input_tokens: int
    output_tokens: int


def main() -> None:
    """Run the tasks and write the results for this Gideon version."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", action="append", choices=[t.name for t in TASKS])
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--runs", type=int, default=1)
    options = parser.parse_args()
    outcomes = []
    for task in [t for t in TASKS if not options.task or t.name in options.task]:
        for _ in range(options.runs):
            with tempfile.TemporaryDirectory() as tmp:
                vault, home = build(Path(tmp))
                run = run_agent(task.prompt, vault, home, options.model, Path(tmp))
                problems = task.check(vault, run["answer"])
            outcomes.append(
                Outcome(
                    task.name,
                    not problems,
                    problems,
                    run["tool_calls"],
                    run["input_tokens"],
                    run["output_tokens"],
                )
            )
            mark = "pass" if not problems else "FAIL " + "; ".join(problems)
            print(
                f"{task.name:<8} {len(run['tool_calls']):>3} calls "
                f"{run['input_tokens']:>8} in {run['output_tokens']:>6} out  {mark}"
            )
    passed = sum(o.passed for o in outcomes)
    print(f"{passed}/{len(outcomes)} passed")
    out = HERE / "results" / f"{__version__}-{options.model}.json"
    out.write_text(
        json.dumps(
            {"gideon": __version__, "model": options.model, "runs": [asdict(o) for o in outcomes]},
            indent=2,
        )
        + "\n"
    )
    print(f"results written to {out.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()
