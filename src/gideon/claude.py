"""Read Claude Code memories and session transcripts, as source material for notes.

Claude Code keeps per-project data under `<home>/projects/<project>/`, where `<home>` is
`~/.claude` (or `$CLAUDE_CONFIG_DIR`) on Linux, macOS, and Windows alike. Everything here
only reads, and only files found by listing those folders, so no path from an agent can
reach anything else.

Session transcripts are JSON Lines in an internal format that changes between releases:
unknown records and broken lines are skipped, never raised.
"""

import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gideon.vault import Note, parse_note

MEMORY_PREFIX = "claude-memory:"
SESSION_PREFIX = "claude-session:"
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


@dataclass(frozen=True)
class Message:
    """One user or assistant message, as plain text."""

    role: str
    timestamp: str | None
    text: str


@dataclass(frozen=True)
class Session:
    """One Claude Code session transcript.

    Attributes:
        id: `claude-session:<session id>`, the source id notes cite.
        project: The project folder name.
        title: The title the user gave the session, else Claude Code's, else the first
            user message, shortened.
        cwd: The working folder, or None.
        branch: The git branch at the start, or None.
        started: The first message's timestamp, or None.
        ended: The last message's timestamp, or None.
        messages: The user and assistant messages, without tool calls, tool results,
            thinking, command output, and system reminders.
        path: The file on disk.
    """

    id: str
    project: str
    title: str
    cwd: str | None
    branch: str | None
    started: str | None
    ended: str | None
    messages: tuple[Message, ...]
    path: Path


# Messages Claude Code adds on the user's behalf: slash commands, their output, task news.
_NOISE = re.compile(r"\s*<(command-[a-z-]+|local-command-[a-z-]+|task-notification)>")
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.DOTALL)
_cache: dict[Path, tuple[tuple[int, int], Session]] = {}


def list_sessions(homes: list[Path], project: str | None = None) -> list[Session]:
    """List session transcripts, most recently active first.

    Args:
        homes: Claude Code folders, such as `~/.claude`. Missing ones are skipped.
        project: Only this project folder, when given.

    Returns:
        The sessions that have at least one message. Each transcript is parsed once and
        cached until the file changes.
    """
    sessions = []
    for home in homes:
        projects = home / "projects"
        for path in projects.glob("*/*.jsonl"):
            if project not in (None, path.parent.name) or not _inside(path, projects):
                continue
            session = _read_session(path)
            if session is not None and session.messages:
                sessions.append(session)
    return sorted(sessions, key=lambda s: s.ended or "", reverse=True)


def find_session(homes: list[Path], session_id: str) -> Session | None:
    """Return the listed session with this id, or None."""
    return next((s for s in list_sessions(homes) if s.id == session_id), None)


def ingested(notes: Iterable[Note]) -> dict[str, float]:
    """Collect the sources notes cite in their frontmatter `sources` list.

    A source is `claude-memory:<project>/<file>`, `claude-session:<id>`, or
    `claude-session:<id>@<n>` for a session whose first `n` messages were filed.

    Args:
        notes: The vault's notes.

    Returns:
        For each cited source id, without `@<n>`, the most messages filed; infinity when
        a note cites it without a count.
    """
    cited: dict[str, float] = {}
    for note in notes:
        sources = (note.frontmatter or {}).get("sources")
        for source in sources if isinstance(sources, list) else [sources]:
            if not isinstance(source, str):
                continue
            base, _, count = source.strip().partition("@")
            filed = int(count) if count.isdigit() else float("inf")
            cited[base] = max(cited.get(base, 0), filed)
    return cited


def _read_session(path: Path) -> Session | None:
    try:
        stat = path.stat()
        key = (stat.st_mtime_ns, stat.st_size)
        if path in _cache and _cache[path][0] == key:
            return _cache[path][1]
        session = _parse_session(path, path.read_bytes())
    except OSError:
        return None
    _cache[path] = (key, session)
    return session


def _parse_session(path: Path, data: bytes) -> Session:
    titles: dict[str, str] = {}
    meta: dict[str, str] = {}
    messages = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        kind = record.get("type")
        if kind == "custom-title" and isinstance(record.get("customTitle"), str):
            titles["custom"] = record["customTitle"]
        elif kind == "ai-title" and isinstance(record.get("aiTitle"), str):
            titles["ai"] = record["aiTitle"]
        elif kind in ("user", "assistant") and not record.get("isMeta"):
            if record.get("isSidechain"):
                continue
            for field in ("cwd", "gitBranch"):
                if isinstance(record.get(field), str):
                    meta.setdefault(field, record[field])
            text = _message_text(record.get("message"))
            if text:
                timestamp = record.get("timestamp")
                messages.append(Message(kind, str(timestamp) if timestamp else None, text))
    first_user = next((m.text for m in messages if m.role == "user"), "")
    stamps = [m.timestamp for m in messages if m.timestamp]
    return Session(
        id=f"{SESSION_PREFIX}{path.stem}",
        project=path.parent.name,
        title=titles.get("custom") or titles.get("ai") or _shorten(first_user),
        cwd=meta.get("cwd"),
        branch=meta.get("gitBranch"),
        started=stamps[0] if stamps else None,
        ended=stamps[-1] if stamps else None,
        messages=tuple(messages),
        path=path,
    )


def _message_text(message: object) -> str:
    """Return the plain text of a message; tool calls, results, and thinking are dropped."""
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = [
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ]
    else:
        return ""
    text = _REMINDER.sub("", "\n\n".join(parts)).strip()
    return "" if _NOISE.match(text) else text


def _shorten(text: str, width: int = 80) -> str:
    line = " ".join(text.split())
    return line if len(line) <= width else line[: width - 1] + "…"


def _inside(path: Path, folder: Path) -> bool:
    """Refuse files that a symlink points outside the Claude Code folder."""
    try:
        return path.resolve().is_relative_to(folder.resolve())
    except OSError:
        return False
