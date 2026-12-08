"""Write notes that follow the vault's schema."""

import datetime
import os
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import yaml

from gideon.lint import check_note
from gideon.schema import SCHEMA_PATH, Schema, SchemaError, parse_schema
from gideon.vault import LinkResolver, in_folders, link_spans, list_files, parse_note

LOG_PATH = ".gideon/log.md"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_HAS_H1 = re.compile(r"^# ", re.M)
_LOG_ENTRY = re.compile(r"^## (\[[^\]\n]+\] [^\n]+)\n\n([^\n]*)$", re.M)
_LOG_TAIL_BYTES = 64 * 1024
_UNSAFE_PART = re.compile(r'[<>:"|?*\x00-\x1f]|~\d|[. ]$')
_HEADING = re.compile(r"^(#{1,6}) +(.+?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_FRONTMATTER = re.compile(r"\A\ufeff?---\r?\n.*?\r?\n---\r?\n", re.S)
_TOP_KEY = re.compile(r"^([^\s#\-][^:]*?|'[^']*'|\"[^\"]*\"):(\s|$)")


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
    root: Path,
    schema: Schema,
    folder: str,
    title: str,
    frontmatter: dict,
    body: str,
    summary: str,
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
        summary: One line saying why the note was written, for the log.

    Returns:
        The path and version of the new note.

    Raises:
        WriteError: The folder is out of reach, the note would break the schema, or a file
            with that name exists. Nothing is written.
    """
    summary = _one_line(summary)
    _log_path(root)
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
    _refuse(rel, _errors(rel, data, schema, files + [rel]))

    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise WriteError(f"a file already exists at '{rel}'") from None
    log_write(root, "create", rel, summary)
    return Written(rel, parse_note(rel, data).hash)


def update_note(
    root: Path,
    schema: Schema,
    rel: str,
    base_version: str,
    summary: str,
    *,
    body: str | None = None,
    append: str | None = None,
    section: str | None = None,
    frontmatter: dict | None = None,
) -> Written:
    """Change a note only if it is still the version the caller read.

    Lines of the frontmatter that are not patched keep their formatting, and the file's
    line endings and byte order mark are kept.

    Args:
        root: The vault root.
        schema: The vault's schema.
        rel: Path of an existing note, relative to the root, as Gideon lists it.
        base_version: The `version` the caller read; the write happens only if it matches.
        summary: One line saying what changed and why, for the log.
        body: Replaces the whole body.
        append: Text added at the end of `section`, or of the note when `section` is None.
        section: A heading, such as `Log` or `### Log`; created at the end if missing.
        frontmatter: Fields to set; a None value removes the field.

    Returns:
        The path and new version of the note.

    Raises:
        WriteError: The note changed since `base_version`, the arguments do not form one
            update, or the result breaks a schema check the note passed before. Nothing is
            written.
    """
    summary = _one_line(summary)
    _log_path(root)
    if body is not None and append is not None:
        raise WriteError("give either body (to replace it) or append, not both")
    if section is not None and append is None:
        raise WriteError("section needs append, the text to add to it")
    if body is None and append is None and not frontmatter:
        raise WriteError("nothing to update: give body, append, or frontmatter")
    path = root / rel
    old = path.read_bytes()
    note = parse_note(rel, old)
    if note.hash != base_version:
        raise WriteError(
            f"'{rel}' changed since you read it (current version {note.hash}); read it again "
            "and redo the update on the new content"
        )
    data = updated_bytes(
        rel, old, body=body, append=append, section=section, frontmatter=frontmatter
    )

    files = list_files(root, schema.ignore)
    before = set(_errors(rel, old, schema, files))
    _refuse(rel, [p for p in _errors(rel, data, schema, files) if p not in before])
    _replace(path, data, base_version)
    log_write(root, "update", rel, summary)
    return Written(rel, parse_note(rel, data).hash)


def updated_bytes(
    rel: str,
    old: bytes,
    *,
    body: str | None = None,
    append: str | None = None,
    section: str | None = None,
    frontmatter: dict | None = None,
) -> bytes:
    """Compute a note's new bytes for an update, without checks against the schema.

    Args:
        rel: Path of the note, for error messages.
        old: The note's current bytes.
        body: Replaces the whole body.
        append: Text added at the end of `section`, or of the note.
        section: A heading to append under.
        frontmatter: Fields to set; a None value removes the field.

    Returns:
        The new bytes, keeping line endings and byte order mark.

    Raises:
        WriteError: The note is not UTF-8, or its frontmatter cannot be patched.
    """
    note = parse_note(rel, old)
    if frontmatter and note.frontmatter_error:
        raise WriteError(
            f"cannot patch the frontmatter of '{rel}': {note.frontmatter_error}; "
            "the user has to fix it first"
        )
    try:
        text = old.decode("utf-8")
    except UnicodeDecodeError:
        raise WriteError(f"'{rel}' is not UTF-8 text; Gideon does not edit it") from None
    bom, text = ("\ufeff", text[1:]) if text.startswith("\ufeff") else ("", text)
    newline = "\r\n" if "\r\n" in text else "\n"
    header, old_body = _split(text.replace("\r\n", "\n"))
    if frontmatter:
        header = _patch_frontmatter(header, note.frontmatter or {}, frontmatter)
    new_body = old_body if body is None else body
    if append is not None:
        new_body = _append(new_body, append, section)
    if new_body and not new_body.endswith("\n"):
        new_body += "\n"
    return (bom + (header + new_body).replace("\n", newline)).encode()


def rename_note(root: Path, schema: Schema, rel: str, new_rel: str, summary: str) -> Written:
    """Move a note to a new path and rewrite every link that points to it.

    Links keep their alias, heading, and embed form. Notes whose links change, and the
    moved note's own relative links, are rewritten only where the target text changes.

    Args:
        root: The vault root.
        schema: The vault's schema.
        rel: Path of an existing note, as Gideon lists it.
        new_rel: The new path from the vault root; `.md` is added when missing.
        summary: One line saying why the note moved, for the log.

    Returns:
        The new path and version of the moved note.

    Raises:
        WriteError: The target exists, is out of reach, or breaks the schema, or a note
            changed while renaming. Nothing is written when the checks fail.
    """
    summary = _one_line(summary)
    _log_path(root)
    new_rel = new_rel.strip().replace("\\", "/").strip("/")
    if not new_rel.endswith(".md"):
        new_rel += ".md"
    folder = _safe_folder(root, schema, posixpath.dirname(new_rel))
    name = posixpath.basename(new_rel)
    # The same spellings that make a folder unsafe could hide the file or reach a stream.
    if name.startswith(".") or _UNSAFE_PART.search(name.removesuffix(".md")):
        raise WriteError(f"cannot rename to '{name}': the file would be hidden or unsafe")
    new_rel = posixpath.join(folder, name)
    files = list_files(root, schema.ignore)
    if rel not in files or not rel.endswith(".md"):
        raise WriteError(f"no note at '{rel}'")
    if new_rel.casefold() in {f.casefold() for f in files if f != rel}:
        raise WriteError(f"a file already exists at '{new_rel}'; choose another path")
    if new_rel == rel:
        raise WriteError(f"'{rel}' is already at that path")
    new_files = sorted(new_rel if f == rel else f for f in files)
    old_resolver, new_resolver = LinkResolver(files), LinkResolver(new_files)

    rewrites: dict[str, tuple[str, bytes, bytes]] = {}
    for source in (f for f in files if f.endswith(".md")):
        old = (root / source).read_bytes()
        moved = source == rel
        new_source = new_rel if moved else source
        data = _relink(old, source, new_source, rel, new_rel, old_resolver, new_resolver)
        if data != old or moved:
            rewrites[source] = (new_source, old, data)

    _, old, data = rewrites[rel]
    before = set(_errors(rel, old, schema, files))
    _refuse(new_rel, [p for p in _errors(new_rel, data, schema, new_files) if p not in before])

    path, new_path = root / rel, root / new_rel
    new_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with new_path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise WriteError(f"a file already exists at '{new_rel}'") from None
    for source, (_, current, linked) in rewrites.items():
        if source != rel:
            _replace(root / source, linked, parse_note("", current).hash)
            log_write(root, "update", source, f"links to {rel} now point to {new_rel}")
    if parse_note("", path.read_bytes()).hash != parse_note("", old).hash:
        raise WriteError(f"'{rel}' changed while renaming; '{new_rel}' has the old content")
    path.unlink()
    log_write(root, "rename", f"{rel} -> {new_rel}", summary)
    return Written(new_rel, parse_note(new_rel, data).hash)


def _relink(
    data: bytes,
    source: str,
    new_source: str,
    rel: str,
    new_rel: str,
    old_resolver: LinkResolver,
    new_resolver: LinkResolver,
) -> bytes:
    """Rewrite the links of one note so they reach the same files after a rename."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    header = _FRONTMATTER.match(text)
    offset = header.end() if header else 0
    body = text[offset:]
    out, last = [], 0
    for start, end, target, kind in sorted(link_spans(body)):
        old_dest = old_resolver.resolve(target, source)
        if old_dest is None or rel not in (old_dest, source):
            continue
        dest = new_rel if old_dest == rel else old_dest
        if kind == "md":
            # Markdown links must stay true relative paths, which other editors follow.
            still = posixpath.normpath(posixpath.join(posixpath.dirname(new_source), target))
            if still.casefold() == dest.casefold():
                continue
        elif new_resolver.resolve(target, new_source) == dest:
            continue
        out += [body[last:start], _spell(target, kind, dest, new_source, new_resolver)]
        last = end
    if not out:
        return data
    return (text[:offset] + "".join(out) + body[last:]).encode()


def _spell(target: str, kind: str, dest: str, source: str, resolver: LinkResolver) -> str:
    """Spell a link target that resolves to `dest`, in the style of the original."""
    keep_md = target.endswith(".md") or not dest.endswith(".md")
    stem = dest if keep_md else dest.removesuffix(".md")
    if kind == "md":
        relative = posixpath.relpath(dest, posixpath.dirname(source) or ".")
        return relative.replace(" ", "%20")
    name = posixpath.basename(stem)
    if "/" not in target and resolver.resolve(name, source) == dest:
        return name
    return stem


def save_schema(root: Path, text: str, summary: str) -> None:
    """Save a vault's first schema; an existing schema is never replaced.

    Args:
        root: The vault root.
        text: The schema as YAML.
        summary: One line saying why, for the log.

    Raises:
        WriteError: The text is not a valid schema, a schema exists, or `.gideon` is a
            symlink. Nothing is written.
    """
    summary = _one_line(summary)
    _log_path(root)
    try:
        parse_schema(text)
    except SchemaError as exc:
        raise WriteError(str(exc)) from exc
    path = root / SCHEMA_PATH
    path.parent.mkdir(exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text if text.endswith("\n") else text + "\n")
    except FileExistsError:
        raise WriteError(
            f"{SCHEMA_PATH} already exists; Gideon does not replace it, the user edits it"
        ) from None
    log_write(root, "create", SCHEMA_PATH, summary)


def log_write(root: Path, action: str, rel: str, summary: str) -> None:
    """Append one entry to the vault's write log, safely across processes.

    Args:
        root: The vault root.
        action: What happened, such as `create` or `update`.
        rel: The note written.
        summary: One line from the agent.
    """
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"## [{stamp}] {action} | {rel}\n\n{summary}\n\n".encode()
    path = _log_path(root)
    path.parent.mkdir(exist_ok=True)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o644), "ab") as log:
        # The lock serializes writers, so entries from two servers never interleave.
        if os.name == "nt":
            import msvcrt

            log.seek(0)
            msvcrt.locking(log.fileno(), msvcrt.LK_LOCK, 1)
            try:
                log.write(entry)
                log.flush()
            finally:
                log.seek(0)
                msvcrt.locking(log.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(log, fcntl.LOCK_EX)
            log.write(entry)


def recent_writes(root: Path, limit: int = 10) -> list[str]:
    """Return the last entries of the write log, newest last.

    Args:
        root: The vault root.
        limit: How many entries to return.

    Returns:
        Entries as `[YYYY-MM-DD HH:MM] action | path: summary`.
    """
    path = root / LOG_PATH
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        return []
    with path.open("rb") as log:
        # Only the tail matters, and the log only grows.
        log.seek(max(0, log.seek(0, os.SEEK_END) - _LOG_TAIL_BYTES))
        tail = log.read().decode("utf-8", errors="replace")
    entries = _LOG_ENTRY.findall(tail)
    return [f"{head}: {summary}" for head, summary in entries[-limit:]]


def render(frontmatter: dict, body: str) -> bytes:
    """Serialize a note: YAML frontmatter, in the given key order, then the body.

    Args:
        frontmatter: Frontmatter fields; an empty mapping writes no frontmatter block.
        body: Markdown text.

    Returns:
        The file's bytes, UTF-8, ending with a newline.
    """
    return (_header(frontmatter) + (body if body.endswith("\n") else body + "\n")).encode()


def _header(frontmatter: dict) -> str:
    return f"---\n{_dump(frontmatter)}---\n" if frontmatter else ""


def _errors(rel: str, data: bytes, schema: Schema, files: list[str]) -> list[str]:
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
    return problems


def _refuse(rel: str, problems: list[str]) -> None:
    if problems:
        raise WriteError(f"'{rel}' would break the schema: " + "; ".join(problems))


def _split(text: str) -> tuple[str, str]:
    """Split a note into its raw frontmatter block (with both `---` lines) and its body."""
    if text.startswith("---\n"):
        end = text.find("\n---", 3)
        if end != -1 and text[end + 4 : end + 5] in ("", "\n"):
            return text[: end + 5], text[end + 5 :]
    return "", text


def _patch_frontmatter(header: str, current: dict, patch: dict) -> str:
    expected = {**current, **patch}
    expected = {k: v for k, v in expected.items() if v is not None}
    # Edit only the lines of patched keys, so comments and the user's style survive.
    lines = header.split("\n")[1:-2] if header else []
    for key, value in patch.items():
        start = next((i for i, line in enumerate(lines) if _top_key(line) == str(key)), None)
        new = [] if value is None else _dump({key: value}).rstrip("\n").split("\n")
        if start is None:
            lines += new
            continue
        end = start + 1
        while end < len(lines) and _top_key(lines[end]) is None:
            end += 1
        lines[start:end] = new
    patched = "---\n" + "".join(line + "\n" for line in lines) + "---\n" if lines else ""
    if parse_note("", patched.encode()).frontmatter != (expected or None):
        # The line edit misread the user's YAML: write it out anew, losing only formatting.
        patched = _header(expected)
    return patched


def _top_key(line: str) -> str | None:
    """Return the key a top-level `key: value` line sets, or None for continuation lines."""
    match = _TOP_KEY.match(line)
    return match.group(1).strip("'\"") if match else None


def _append(body: str, text: str, section: str | None) -> str:
    text = text.strip("\n")
    lines = body.rstrip("\n").split("\n") if body.strip() else []
    if section is None:
        return "\n".join([*lines, "", text] if lines else [text]) + "\n"
    level = len(section) - len(section.lstrip("#")) or 2
    name = section.lstrip("#").strip()
    # forge-simplicity: headings inside code blocks count, revisit when a vault trips on it
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if (m := _HEADING.match(line)) and m.group(2).casefold() == name.casefold()
        ),
        None,
    )
    if start is None:
        return "\n".join([*lines, "", f"{'#' * level} {name}", "", text]).lstrip("\n") + "\n"
    own = len(lines[start]) - len(lines[start].lstrip("#"))
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if (m := _HEADING.match(lines[i])) and len(m.group(1)) <= own
        ),
        len(lines),
    )
    last = end
    while last > start + 1 and not lines[last - 1].strip():
        last -= 1
    # A list item added to a list continues it; anything else starts a new paragraph.
    joins_list = _LIST_ITEM.match(lines[last - 1]) and _LIST_ITEM.match(text)
    added = [text] if joins_list else ["", text]
    if end < len(lines):
        added.append("")
    lines[last:end] = added
    return "\n".join(lines) + "\n"


def _replace(path: Path, data: bytes, base_version: str) -> None:
    """Write a file atomically: readers see the old or the new content, never a mix."""
    tmp = path.with_name(f".{path.name}.gideon-tmp")
    # Exclusive create refuses a symlink planted at the temporary name.
    tmp.unlink(missing_ok=True)
    with tmp.open("xb") as handle:
        handle.write(data)
    try:
        # forge-simplicity: an edit landing between this check and the rename is lost,
        # revisit if users report it; the window is a few milliseconds.
        if parse_note("", path.read_bytes()).hash != base_version:
            raise WriteError(f"'{path.name}' changed while writing; read it again")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _dump(data: dict) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True)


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


def _log_path(root: Path) -> Path:
    """Return the log's path, refusing links that could point outside the vault."""
    path = root / LOG_PATH
    if path.parent.is_symlink() or path.is_symlink():
        raise WriteError(f"{LOG_PATH} or its folder is a symlink; Gideon does not write there")
    return path


def _one_line(summary: str) -> str:
    line = " ".join(summary.split())
    if not line:
        raise WriteError("summary is required: one line saying what you wrote and why")
    return line


def _slugify(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
