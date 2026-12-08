"""Read Claude Code memories, as source material for notes.

Claude Code keeps per-project data under `<home>/projects/<project>/`, where `<home>` is
`~/.claude` (or `$CLAUDE_CONFIG_DIR`) on Linux, macOS, and Windows alike. Everything here
only reads, and only files found by listing those folders, so no path from an agent can
reach anything else.
"""

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gideon.vault import parse_note

MEMORY_PREFIX = "claude-memory:"
# The memory folder's index only points at the other files.
_MEMORY_INDEX = "MEMORY.md"


def default_homes() -> list[Path]:
    """Return the Claude Code folders to read when none are given."""
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return [Path(env) if env else Path.home() / ".claude"]


@dataclass(frozen=True)
class Memory:
    """One Claude Code memory file.

    Attributes:
        id: `claude-memory:<project>/<file>`, the source id notes cite.
        project: The project folder name, which Claude Code derives from the working folder.
        name: The memory's `name`, else its file name.
        description: The memory's one-line `description`, or empty.
        type: The memory's `type` (`user`, `feedback`, `project`, `reference`), or None.
        modified: When the file last changed, as ISO 8601 in UTC.
        path: The file on disk.
    """

    id: str
    project: str
    name: str
    description: str
    type: str | None
    modified: str
    path: Path


def list_memories(homes: list[Path], project: str | None = None) -> list[Memory]:
    """List the memory files of every project, sorted by project and file name.

    Args:
        homes: Claude Code folders, such as `~/.claude`. Missing ones are skipped.
        project: Only this project folder, when given.

    Returns:
        The memories. Unreadable files are skipped; malformed frontmatter falls back to
        the file name.
    """
    memories = []
    for home in homes:
        projects = home / "projects"
        for path in sorted(projects.glob("*/memory/*.md")):
            name = path.parent.parent.name
            if project not in (None, name) or path.name == _MEMORY_INDEX:
                continue
            if not _inside(path, projects):
                continue
            try:
                data, mtime = path.read_bytes(), path.stat().st_mtime
            except OSError:
                continue
            meta = parse_note(path.name, data).frontmatter or {}
            nested = meta.get("metadata")
            kind = meta.get("type") or (nested.get("type") if isinstance(nested, dict) else None)
            memories.append(
                Memory(
                    id=f"{MEMORY_PREFIX}{name}/{path.name}",
                    project=name,
                    name=str(meta.get("name") or path.stem),
                    description=str(meta.get("description") or ""),
                    type=str(kind) if kind else None,
                    modified=datetime.fromtimestamp(mtime, UTC).isoformat(timespec="seconds"),
                    path=path,
                )
            )
    return memories


def find_memory(homes: list[Path], memory_id: str) -> Memory | None:
    """Return the listed memory with this id, or None."""
    return next((m for m in list_memories(homes) if m.id == memory_id), None)


def _inside(path: Path, folder: Path) -> bool:
    """Refuse files that a symlink points outside the Claude Code folder."""
    try:
        return path.resolve().is_relative_to(folder.resolve())
    except OSError:
        return False
