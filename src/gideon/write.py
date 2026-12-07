"""Write notes that follow the vault's schema."""

import datetime
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import yaml

from gideon.lint import check_note
from gideon.schema import Schema
from gideon.vault import LinkResolver, in_folders, list_files, parse_note

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_HAS_H1 = re.compile(r"^# ", re.M)
_UNSAFE_PART = re.compile(r'[<>:"|?*\x00-\x1f]|~\d|[. ]$')


class WriteError(Exception):
    """A write was refused; the message says what to fix. Nothing was written."""


@dataclass(frozen=True)
class Written:
    """A note as written to disk.

    Attributes:
        path: Path relative to the vault root, with `/` separators.
        version: SHA-256 of the file's bytes, as `read_note` returns it.
    """

    path: str
    version: str


class _Dumper(yaml.SafeDumper):
    """Safe YAML dumper that writes date strings without quotes, as Obsidian does."""


_Dumper.yaml_implicit_resolvers = {
    key: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in yaml.SafeDumper.yaml_implicit_resolvers.items()
}


def create_note(
    root: Path, schema: Schema, folder: str, title: str, frontmatter: dict, body: str
) -> Written:
    """Create a note named and checked by the folder's rule.

    The file name comes from the title: a slug, prefixed with the frontmatter `date` (or
    today) when the folder's naming is `date`. When the folder requires `title`, a missing
    `title` field is filled from `title`; otherwise a body without an H1 gets one.

    Args:
        root: The vault root.
        schema: The vault's schema.
        folder: Folder path from the vault root; `.` or empty for the root.
        title: The note's title.
        frontmatter: Frontmatter fields, written in the given order.
        body: Markdown text after the frontmatter.

    Returns:
        The path and version of the new note.

    Raises:
        WriteError: The folder is out of reach, the note would break the schema, or a file
            with that name exists. Nothing is written.
    """
    folder = _safe_folder(root, schema, folder)
    slug = _slugify(title)
    if not slug:
        raise WriteError("title needs at least one letter or digit to name the file")
    frontmatter = dict(frontmatter)
    match = schema.rule_for(posixpath.join(folder, "x.md"))
    rule = match[1] if match else None
    if rule and "title" in schema.required_for(rule) and not frontmatter.get("title"):
        frontmatter["title"] = title
    elif "title" not in frontmatter and not _HAS_H1.search(body):
        body = f"# {title}\n\n{body}"
    stem = slug
    if rule and rule.naming == "date":
        date = str(frontmatter.get("date") or "")
        day = date[:10] if _DATE.match(date) else datetime.date.today().isoformat()
        stem = f"{day}-{slug}"
    rel = posixpath.normpath(posixpath.join(folder, stem + ".md"))
    data = render(frontmatter, body)

    files = list_files(root, schema.ignore)
    if rel.casefold() in {f.casefold() for f in files}:
        raise WriteError(f"a note already exists at '{rel}'; update it or choose another title")
    _check(rel, data, schema, files + [rel])

    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise WriteError(f"a file already exists at '{rel}'") from None
    return Written(rel, parse_note(rel, data).hash)


def render(frontmatter: dict, body: str) -> bytes:
    """Serialize a note: YAML frontmatter, in the given key order, then the body.

    Args:
        frontmatter: Frontmatter fields; an empty mapping writes no frontmatter block.
        body: Markdown text.

    Returns:
        The file's bytes, UTF-8, ending with a newline.
    """
    text = body if body.endswith("\n") else body + "\n"
    if frontmatter:
        fm = yaml.dump(frontmatter, Dumper=_Dumper, sort_keys=False, allow_unicode=True)
        text = f"---\n{fm}---\n{text}"
    return text.encode()


def _check(rel: str, data: bytes, schema: Schema, files: list[str]) -> None:
    note = parse_note(rel, data)
    problems = [
        f.message
        for f in check_note(note, schema)
        if f.severity == "error" and f.rule not in schema.disabled_rules
    ]
    if "broken-link" not in schema.disabled_rules and not schema.is_raw(rel):
        resolver = LinkResolver(files)
        problems += [
            f"link to '{t}' does not resolve" for t in note.links if not resolver.resolve(t, rel)
        ]
    if problems:
        raise WriteError(f"'{rel}' would break the schema: " + "; ".join(problems))


def _safe_folder(root: Path, schema: Schema, folder: str) -> str:
    rel = posixpath.normpath(folder.strip().replace("\\", "/").strip("/") or ".")
    rel = "" if rel == "." else rel
    # Windows drops trailing dots and spaces and reads `:` as a stream and `~1` as a short
    # name, so such spellings could reach a hidden or ignored folder.
    if any(p.startswith(".") or _UNSAFE_PART.search(p) for p in rel.split("/") if p):
        raise WriteError(f"cannot write to '{folder}': it is outside the vault or hidden")
    vault = root.resolve()
    # resolve() follows symlinks and, on Windows and macOS, gives existing folders their
    # on-disk spelling, so the checks below see the folder the OS would write to.
    real = (root / rel).resolve()
    if not real.is_relative_to(vault):
        raise WriteError(f"cannot write to '{folder}': it leads outside the vault")
    canonical = _fold(real.relative_to(vault).as_posix())
    if any(p.startswith(".") for p in canonical.split("/")) or in_folders(
        posixpath.join(canonical, "x.md"), [_fold(entry) for entry in schema.ignore]
    ):
        raise WriteError(f"cannot write to '{folder}': it is hidden or ignored by the schema")
    return rel


def _fold(path: str) -> str:
    """Spell a path the way case-insensitive file systems compare it."""
    return unicodedata.normalize("NFC", path).casefold()


def _slugify(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
