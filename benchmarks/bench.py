"""Time search, sync, and lint on a synthetic vault.

Run with `uv run python benchmarks/bench.py 10000 50000`. The vault and the index are built
in a temporary folder and removed afterwards.
"""

import os
import random
import sys
import tempfile
import time
from pathlib import Path

WORDS = [
    *("cache", "redis", "queue", "index", "schema", "vault", "link", "note", "idea"),
    *("project", "meeting", "decision", "review", "deploy", "latency", "budget", "design"),
    *("memory", "session", "agent", "search", "lint", "folder", "rename", "archive"),
]
FOLDERS = ["ideas", "projects", "meetings", "resources", "archive"]
SCHEMA = """\
required_fields: [type, tags]
folders:
  ideas: {type: idea}
  projects: {type: project, status: [active, done]}
  meetings: {type: meeting, naming: date}
  resources: {type: resource}
  archive: {}
"""


def build_vault(root: Path, count: int) -> None:
    """Write `count` notes with frontmatter, tags, prose, and links between them."""
    rng = random.Random(count)
    names = [f"note-{i}" for i in range(count)]
    # A realistic vault has a few thousand distinct tags, most of them rare.
    tags = [f"{rng.choice(WORDS)}-{i}" for i in range(max(50, count // 10))]
    (root / ".gideon").mkdir(parents=True)
    (root / ".gideon/schema.yaml").write_text(SCHEMA)
    for folder in FOLDERS:
        (root / folder).mkdir()
    for i, name in enumerate(names):
        folder = FOLDERS[i % len(FOLDERS)]
        type_ = {"archive": "idea"}.get(folder, folder.rstrip("s"))
        status = "\nstatus: active" if folder == "projects" else ""
        file = f"2026-01-{i % 28 + 1:02d}-{name}" if folder == "meetings" else name
        body = " ".join(rng.choice(WORDS) for _ in range(200))
        links = " ".join(f"[[{rng.choice(names)}]]" for _ in range(3))
        note_tags = ", ".join(rng.sample(tags, 3))
        (root / folder / f"{file}.md").write_text(
            f"---\ntype: {type_}{status}\ntags: [{note_tags}]\n---\n# {name}\n\n{body}\n\n{links}\n"
        )


def timed(label: str, func, repeat: int = 1) -> object:
    """Run `func` `repeat` times and print the best time in milliseconds."""
    best, result = float("inf"), None
    for _ in range(repeat):
        start = time.perf_counter()
        result = func()
        best = min(best, time.perf_counter() - start)
    print(f"  {label:<22} {best * 1000:>9.1f} ms")
    return result


def bench(count: int) -> None:
    """Build a vault of `count` notes and time the operations agents wait on."""
    from gideon.index import VaultIndex
    from gideon.lint import lint_vault
    from gideon.schema import load_schema

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["GIDEON_CACHE_DIR"] = f"{tmp}/cache"
        root = Path(tmp) / "vault"
        build_vault(root, count)
        print(f"{count} notes")
        index = VaultIndex(root)
        timed("first sync", index.sync)
        timed("no-op sync", index.sync, repeat=3)
        timed("search", lambda: index.search("redis latency"), repeat=5)
        timed("search with filters", lambda: index.search("cache", type="idea"), repeat=5)
        timed("lint", lambda: lint_vault(root, load_schema(root)))
        index.close()


if __name__ == "__main__":
    for count in [int(arg) for arg in sys.argv[1:]] or [10_000]:
        bench(count)
