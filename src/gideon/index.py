"""Keep a SQLite full-text index of a vault in the user's cache folder."""

import hashlib
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TypedDict

from gideon.vault import LinkResolver, list_files, parse_note

_TOKEN = re.compile(r"\w+", re.UNICODE)
# Bump when what is stored per note changes, so old caches are rebuilt from the files.
_INDEX_VERSION = 2
_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    hash TEXT NOT NULL,
    title TEXT NOT NULL,
    type TEXT,
    status TEXT,
    tags TEXT NOT NULL,
    links TEXT NOT NULL
);
-- The rowid of notes_fts is notes.id: FTS5 finds rows by rowid, not by an UNINDEXED column.
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
    path UNINDEXED, title, tags, body, tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS links (source TEXT NOT NULL, target TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS links_target ON links (target);
"""


class VaultIndexError(Exception):
    """The index cannot be opened or used."""


class NoteSummary(TypedDict):
    """A note as listed in search results."""

    path: str
    title: str
    type: str | None
    status: str | None
    tags: list[str]


class SearchHit(NoteSummary):
    """A search result with the matching passage."""

    snippet: str


def cache_dir() -> Path:
    """Return the folder for Gideon's derived data, outside any vault.

    `GIDEON_CACHE_DIR` overrides the platform default.
    """
    if override := os.environ.get("GIDEON_CACHE_DIR"):
        return Path(override)
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = home / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache")
    return base / "gideon"


class VaultIndex:
    """Full-text index of one vault, rebuilt from the files whenever they change."""

    def __init__(self, root: Path, ignore: Iterable[str] = ()) -> None:
        """Open (or create) the index for a vault.

        Args:
            root: The vault root.
            ignore: Folders to skip, in the format of `vault.matches_folder`.

        Raises:
            VaultIndexError: SQLite lacks FTS5 or the database cannot be opened.
        """
        self.root = root
        self.ignore = list(ignore)
        key = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]
        path = cache_dir() / f"{key}.sqlite"
        try:
            # The index holds the full text of every note: keep it private to this user.
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.parent.chmod(0o700)
            self._db = sqlite3.connect(path, timeout=10, check_same_thread=False)
            # WAL lets several MCP sessions read while one of them syncs.
            self._db.execute("PRAGMA journal_mode=WAL")
            if self._db.execute("PRAGMA user_version").fetchone()[0] != _INDEX_VERSION:
                self._db.executescript(
                    "DROP TABLE IF EXISTS notes; DROP TABLE IF EXISTS notes_fts;"
                    f" DROP TABLE IF EXISTS links; PRAGMA user_version = {_INDEX_VERSION};"
                )
            self._db.executescript(_SCHEMA_SQL)
        except sqlite3.OperationalError as exc:
            if "fts5" in str(exc):
                raise VaultIndexError(
                    "this Python's SQLite has no FTS5 full-text search; "
                    "install Python with uv (`uv python install`) or from python.org"
                ) from exc
            raise VaultIndexError(f"cannot open the index at {path}: {exc}") from exc

    def close(self) -> None:
        """Close the database connection."""
        self._db.close()

    def sync(self) -> dict[str, int]:
        """Bring the index in line with the files on disk.

        Only files whose modification time or size changed are read again.

        Returns:
            How many notes were added or updated (`changed`) and removed (`removed`).
        """
        # shortcut: stats every file on each sync, use OS file events if vaults outgrow it
        files = list_files(self.root, self.ignore)
        notes = {p for p in files if p.endswith(".md")}
        known = {
            path: (mtime, size)
            for path, mtime, size in self._db.execute("SELECT path, mtime_ns, size FROM notes")
        }
        changed = 0
        with self._db:
            for path in sorted(notes):
                stat = (self.root / path).stat()
                if known.get(path) == (stat.st_mtime_ns, stat.st_size):
                    continue
                self._store(path, stat.st_mtime_ns, stat.st_size)
                changed += 1
            removed = known.keys() - notes
            for path in removed:
                self._delete(path)
            if changed or removed:
                self._rebuild_links(files)
        return {"changed": changed, "removed": len(removed)}

    def search(
        self,
        query: str,
        *,
        type: str | None = None,
        status: str | None = None,
        tag: str | None = None,
        folder: str | None = None,
        limit: int = 10,
    ) -> list[SearchHit]:
        """Find notes whose title, tags, or text contain every word of the query.

        Matching ignores case and accents. Punctuation and FTS5 operators in the query are
        treated as plain text.

        Args:
            query: Words to look for.
            type: Only notes with this `type`.
            status: Only notes with this `status`.
            tag: Only notes with this tag.
            folder: Only notes inside this folder (path from the vault root).
            limit: Maximum number of results.

        Returns:
            Best matches first.
        """
        words = _TOKEN.findall(query)
        if not words:
            return []
        match = " ".join('"' + w.replace('"', '""') + '"' for w in words)
        where, params = _filters(type, status, tag, folder)
        rows = self._db.execute(
            "SELECT n.path, n.title, n.type, n.status, n.tags,"
            " snippet(notes_fts, 3, '**', '**', '…', 16)"
            " FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid"
            f" WHERE notes_fts MATCH ? {where} ORDER BY bm25(notes_fts, 0, 10, 5, 1) LIMIT ?",
            [match, *params, limit],
        )
        return [SearchHit(**_summary(row), snippet=row[5]) for row in rows]

    def list_notes(
        self,
        *,
        type: str | None = None,
        status: str | None = None,
        tag: str | None = None,
        folder: str | None = None,
        limit: int = 100,
    ) -> list[NoteSummary]:
        """List notes by path, optionally filtered by frontmatter or folder.

        Args:
            type: Only notes with this `type`.
            status: Only notes with this `status`.
            tag: Only notes with this tag.
            folder: Only notes inside this folder (path from the vault root).
            limit: Maximum number of results.

        Returns:
            Notes sorted by path.
        """
        where, params = _filters(type, status, tag, folder)
        rows = self._db.execute(
            "SELECT n.path, n.title, n.type, n.status, n.tags FROM notes n"
            f" WHERE 1 {where} ORDER BY n.path LIMIT ?",
            [*params, limit],
        )
        return [_summary(row) for row in rows]

    def backlinks(self, path: str) -> list[str]:
        """List the notes that link to a file.

        Args:
            path: File path relative to the vault root.

        Returns:
            Paths of the linking notes, sorted.
        """
        rows = self._db.execute(
            "SELECT DISTINCT source FROM links WHERE target = ? AND source != ? ORDER BY source",
            (path, path),
        )
        return [row[0] for row in rows]

    def stats(self) -> dict[str, dict[str, int]]:
        """Count notes per top-level folder, type, status, and tag."""
        counts: dict[str, dict[str, int]] = {"folder": {}, "type": {}, "status": {}, "tag": {}}
        for path, type_, status, tags in self._db.execute(
            "SELECT path, type, status, tags FROM notes"
        ):
            folder = path.split("/", 1)[0] if "/" in path else "."
            for field, value in (("folder", folder), ("type", type_), ("status", status)):
                if value:
                    counts[field][value] = counts[field].get(value, 0) + 1
            for tag in json.loads(tags):
                counts["tag"][tag] = counts["tag"].get(tag, 0) + 1
        return counts

    def _store(self, path: str, mtime_ns: int, size: int) -> None:
        note = parse_note(path, (self.root / path).read_bytes())
        fm = note.frontmatter or {}
        type_ = str(fm["type"]) if fm.get("type") else None
        status = str(fm["status"]) if fm.get("status") else None
        self._delete(path)
        cursor = self._db.execute(
            "INSERT INTO notes (path, mtime_ns, size, hash, title, type, status, tags, links)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                path,
                mtime_ns,
                size,
                note.hash,
                note.title,
                type_,
                status,
                json.dumps(note.tags, ensure_ascii=False),
                json.dumps(note.links, ensure_ascii=False),
            ),
        )
        self._db.execute(
            "INSERT INTO notes_fts (rowid, path, title, tags, body) VALUES (?, ?, ?, ?, ?)",
            (cursor.lastrowid, path, note.title, " ".join(note.tags), note.body),
        )

    def _delete(self, path: str) -> None:
        row = self._db.execute("SELECT id FROM notes WHERE path = ?", (path,)).fetchone()
        if row:
            self._db.execute("DELETE FROM notes WHERE id = ?", row)
            self._db.execute("DELETE FROM notes_fts WHERE rowid = ?", row)

    def _rebuild_links(self, files: list[str]) -> None:
        # Resolution depends on every file name in the vault, so one new file can change it.
        resolver = LinkResolver(files)
        self._db.execute("DELETE FROM links")
        rows = self._db.execute("SELECT path, links FROM notes").fetchall()
        self._db.executemany(
            "INSERT INTO links VALUES (?, ?)",
            (
                (source, resolved)
                for source, links in rows
                for target in json.loads(links)
                if (resolved := resolver.resolve(target, source))
            ),
        )


def _filters(
    type: str | None, status: str | None, tag: str | None, folder: str | None
) -> tuple[str, list[str]]:
    clauses, params = [], []
    if type:
        clauses.append("n.type = ?")
        params.append(type)
    if status:
        clauses.append("n.status = ?")
        params.append(status)
    if tag:
        clauses.append("EXISTS (SELECT 1 FROM json_each(n.tags) WHERE value = ?)")
        params.append(tag.lstrip("#"))
    if folder and folder.strip("/"):
        clauses.append("substr(n.path, 1, ?) = ?")
        prefix = folder.strip("/") + "/"
        params.extend([len(prefix), prefix])
    return "".join(f" AND {c}" for c in clauses), params


def _summary(row: tuple) -> NoteSummary:
    path, title, type_, status, tags = row[:5]
    return NoteSummary(path=path, title=title, type=type_, status=status, tags=json.loads(tags))
