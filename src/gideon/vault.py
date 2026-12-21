"""Read the notes of a vault: frontmatter, title, tags, and links."""

import hashlib
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from urllib.parse import unquote

import yaml

_FENCED_CODE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.M | re.S)
_INLINE_CODE = re.compile(r"(`+)[^\n]+?\1")
_WIKILINK = re.compile(r"!?\[\[([^\[\]]+?)\]\]")
_MD_LINK = re.compile(r"!?\[[^\]]*\]\(<?([^)>\s]+)>?\)")
_H1 = re.compile(r"^# +(.+?)\s*#*\s*$", re.M)
# Obsidian tags start after whitespace or at a line start, so URL anchors and headings are skipped.
_INLINE_TAG = re.compile(r"(?<!\S)#([\w/-]+)")


class _StringDateLoader(yaml.SafeLoader):
    """Safe YAML loader that keeps dates as strings and refuses aliases."""

    def compose_node(self, parent: yaml.Node | None, index: object) -> yaml.Node | None:
        """Compose a node, refusing aliases, which can expand a tiny note into a huge object."""
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("aliases (*name) are not allowed in frontmatter")
        return super().compose_node(parent, index)


class _FastStringDateLoader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    """libyaml's safe loader, ten times faster; used only on text that cannot hold an alias."""


# Dates stay strings so they round-trip unchanged and serialize to JSON.
_StringDateLoader.yaml_implicit_resolvers = _FastStringDateLoader.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


@dataclass(frozen=True)
class Note:
    """One markdown note, as read from disk.

    Attributes:
        path: Path relative to the vault root, with `/` separators.
        frontmatter: The YAML frontmatter, or None when the note has none or it is invalid.
        frontmatter_error: Why the frontmatter could not be read, or None.
        body: The text after the frontmatter.
        links: Targets of wikilinks and relative markdown links, in order, without
            aliases or heading anchors. Links inside code are left out.
        hash: SHA-256 of the file's bytes, used to detect concurrent edits.
    """

    path: str
    frontmatter: dict | None
    frontmatter_error: str | None
    body: str
    links: tuple[str, ...]
    hash: str

    @property
    def title(self) -> str:
        """Return the frontmatter title, else the first H1, else the file name."""
        if self.frontmatter and isinstance(self.frontmatter.get("title"), str):
            return self.frontmatter["title"]
        heading = _H1.search(_strip_code(self.body))
        return heading.group(1) if heading else posixpath.splitext(posixpath.basename(self.path))[0]

    @cached_property
    def tags(self) -> list[str]:
        """Return the frontmatter tags, then the inline `#tags` of the body, without repeats."""
        return list(dict.fromkeys(self.frontmatter_tags + self.inline_tags))

    @cached_property
    def inline_tags(self) -> list[str]:
        """Return the `#tags` written in the body, outside code and links, without the `#`."""
        masked = _WIKILINK.sub(_blank, _MD_LINK.sub(_blank, _strip_code(self.body)))
        found = (m.group(1).rstrip("/") for m in _INLINE_TAG.finditer(masked))
        # Obsidian needs a non-digit in a tag: `#2026` is not one.
        return list(dict.fromkeys(t for t in found if re.search(r"[^\W\d]", t)))

    @cached_property
    def frontmatter_tags(self) -> list[str]:
        """Return the frontmatter tags, without a leading `#`."""
        raw = (self.frontmatter or {}).get("tags") or []
        if isinstance(raw, str):
            raw = raw.replace(",", " ").split()
        return [str(tag).lstrip("#") for tag in raw if str(tag).strip("# ")]


def parse_note(path: str, data: bytes) -> Note:
    """Parse a note from its raw bytes.

    Args:
        path: Path relative to the vault root, with `/` separators.
        data: The file's content.

    Returns:
        The parsed note. Invalid frontmatter is reported in `frontmatter_error`, never raised.
    """
    text = data.decode("utf-8", errors="replace").removeprefix("﻿").replace("\r\n", "\n")
    frontmatter, error, body = _split_frontmatter(text)
    return Note(
        path=path,
        frontmatter=frontmatter,
        frontmatter_error=error,
        body=body,
        links=tuple(_extract_links(body)),
        hash=hashlib.sha256(data).hexdigest(),
    )


def matches_folder(folder: str, entries: Iterable[str]) -> bool:
    """Tell whether a folder is named by any entry.

    Args:
        folder: Folder path relative to the vault root, with `/` separators.
        entries: Folder names (match at any depth) or paths from the root (contain a `/`).

    Returns:
        True when an entry names this folder.
    """
    name = folder.rsplit("/", 1)[-1]
    for entry in entries:
        entry = entry.strip("/")
        if entry == folder or ("/" not in entry and entry == name):
            return True
    return False


def in_folders(path: str, entries: Iterable[str]) -> bool:
    """Tell whether a file sits anywhere inside a folder named by the entries.

    Args:
        path: File path relative to the vault root, with `/` separators.
        entries: Same format as in `matches_folder`.

    Returns:
        True when one of the file's parent folders matches.
    """
    entries = list(entries)
    parts = path.split("/")[:-1]
    return any(matches_folder("/".join(parts[: i + 1]), entries) for i in range(len(parts)))


def list_files(root: Path, ignore: Iterable[str] = ()) -> list[str]:
    """List every file in the vault, skipping hidden and ignored folders.

    Args:
        root: The vault root.
        ignore: Folders to skip, in the format of `matches_folder`.

    Returns:
        Sorted paths relative to the root, with `/` separators.
    """
    ignore = list(ignore)
    found = []
    for directory, subdirs, files in root.walk():
        rel_dir = directory.relative_to(root).as_posix()
        subdirs[:] = [
            name
            for name in subdirs
            if not name.startswith(".") and not matches_folder(_join(rel_dir, name), ignore)
        ]
        # Symlinked files could expose content from outside the vault.
        found.extend(
            _join(rel_dir, name)
            for name in files
            if not name.startswith(".") and not (directory / name).is_symlink()
        )
    return sorted(found)


def iter_notes(root: Path, ignore: Iterable[str] = ()) -> Iterator[Note]:
    """Read every markdown note in the vault.

    Args:
        root: The vault root.
        ignore: Folders to skip, in the format of `matches_folder`.

    Yields:
        Each `.md` note, in path order.
    """
    for path in list_files(root, ignore):
        if path.endswith(".md"):
            yield parse_note(path, (root / path).read_bytes())


class LinkResolver:
    """Resolve link targets to vault files the way Obsidian does."""

    def __init__(self, paths: Iterable[str]) -> None:
        """Index the vault's files.

        Args:
            paths: Every file in the vault, relative to the root, with `/` separators.
        """
        self._exact: dict[str, str] = {}
        self._by_name: dict[str, list[str]] = defaultdict(list)
        for path in sorted(paths):
            self._exact[path.lower()] = path
            name = posixpath.basename(path).lower()
            self._by_name[name].append(path)
            if name.endswith(".md"):
                self._by_name[name.removesuffix(".md")].append(path)

    def resolve(self, target: str, source: str = "") -> str | None:
        """Find the file a link points to.

        Tries the target as a path from the root, then relative to the linking note, then
        as a file name anywhere in the vault. Matching ignores case.

        Args:
            target: The link target, as stored in `Note.links`.
            source: Path of the note that holds the link.

        Returns:
            The resolved path, or None when nothing matches.
        """
        target = target.strip().lower()
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(source.lower()), target))
        for candidate in (target, relative):
            for path in (candidate, candidate + ".md"):
                if path in self._exact:
                    return self._exact[path]
        matches = self._by_name.get(posixpath.basename(target), [])
        if not matches:
            return None
        # Several files share the name: prefer one next to the linking note, as Obsidian does.
        folder = posixpath.dirname(source)
        return next((m for m in matches if posixpath.dirname(m) == folder), matches[0])


def _split_frontmatter(text: str) -> tuple[dict | None, str | None, str]:
    if not text.startswith("---\n"):
        return None, None, text
    end = text.find("\n---", 3)
    if end == -1 or text[end + 4 : end + 5] not in ("", "\n"):
        return None, "frontmatter has no closing '---' line", text
    raw, body = text[4:end], text[end + 5 :]
    try:
        # Both loaders are safe ones, so tags like !!python/object are rejected. An alias
        # needs a `*`, so text without one can skip the slower alias check.
        loader = _StringDateLoader if "*" in raw else _FastStringDateLoader
        data = yaml.load(raw, Loader=loader)
    except (yaml.YAMLError, RecursionError) as exc:
        return None, f"invalid YAML: {exc}".splitlines()[0], body
    if data is None:
        return {}, None, body
    if not isinstance(data, dict):
        return None, "frontmatter is not a key-value mapping", body
    return data, None, body


def _strip_code(text: str) -> str:
    return _INLINE_CODE.sub("", _FENCED_CODE.sub("", text))


def _extract_links(body: str) -> Iterator[str]:
    for _, _, target, _ in link_spans(body):
        yield target


def link_spans(text: str) -> Iterator[tuple[int, int, str, str]]:
    """Find the link targets in markdown text, outside code.

    Args:
        text: Markdown text.

    Yields:
        `(start, end, target, kind)` for each link: `text[start:end]` is the part to
        replace to point the link elsewhere (without alias, heading, or `.md`-less
        changes), `target` is as stored in `Note.links`, and `kind` is `wiki` or `md`.
        Wikilinks come first, then markdown links.
    """
    # Blank out code with spaces of the same length, so offsets match the original text.
    masked = _INLINE_CODE.sub(_blank, _FENCED_CODE.sub(_blank, text))
    for match in _WIKILINK.finditer(masked):
        start = match.start(1)
        # In tables the alias pipe is escaped as `\|`, leaving a trailing backslash.
        raw = re.match(r"[^#^|]*", match.group(1)).group(0).rstrip("\\")
        target = raw.strip()
        if target:
            yield start, start + len(raw.rstrip()), target, "wiki"
    for match in _MD_LINK.finditer(masked):
        url = match.group(1).split("#", 1)[0]
        target = unquote(url)
        # Skip URLs (scheme:...) and query-only links such as Google Docs tab anchors.
        if target and ":" not in target and not target.startswith("?"):
            yield match.start(1), match.start(1) + len(url), target, "md"


def _blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _join(folder: str, name: str) -> str:
    return name if folder == "." else f"{folder}/{name}"
