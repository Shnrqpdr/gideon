"""Propose and apply mechanical fixes for lint findings."""

import difflib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from gideon.lint import fold_tag, is_hard_wrapped, unwrap
from gideon.schema import Schema
from gideon.vault import Note, list_files, parse_note
from gideon.write import WriteError, Written, update_note, updated_bytes

# Each fix kind, and the lint rule whose findings it removes.
FIX_RULES = {
    "tag-alias": "tag-alias",
    "tag-spelling": "similar-tags",
    "missing-type": "missing-field",
    "hard-wrap": "hard-wrap",
}


@dataclass(frozen=True)
class Fix:
    """A proposed change to one note.

    Attributes:
        path: The note to change.
        rule: The fix kind, a key of `FIX_RULES`.
        version: The note's version the proposal was computed from.
        description: What the fix does, in one line.
        diff: Unified diff of the change.
    """

    path: str
    rule: str
    version: str
    description: str
    diff: str


def propose_fixes(root: Path, schema: Schema) -> list[Fix]:
    """List the fixes that apply to the vault, without writing anything.

    Args:
        root: The vault root.
        schema: The vault's schema.

    Returns:
        Fixes sorted by path, then fix kind.
    """
    notes = _notes(root, schema)
    spellings = _spellings(notes, schema)
    fixes = []
    for note in notes:
        data = (root / note.path).read_bytes()
        for rule in FIX_RULES:
            change = _change(note, rule, schema, spellings)
            if change is None:
                continue
            description, update = change
            try:
                new = updated_bytes(note.path, data, **update)
            except WriteError:
                continue
            fixes.append(Fix(note.path, rule, note.hash, description, _diff(note.path, data, new)))
    return fixes


def apply_fix(root: Path, schema: Schema, path: str, rule: str, version: str) -> Written:
    """Apply one fix to a note, only if the note is still at `version`.

    Args:
        root: The vault root.
        schema: The vault's schema.
        path: The note, as `propose_fixes` lists it.
        rule: The fix kind.
        version: The version the fix was proposed for.

    Returns:
        The note's path and new version.

    Raises:
        WriteError: The note changed, the fix no longer applies, or the result breaks the
            schema. Nothing is written.
    """
    if rule not in FIX_RULES:
        raise WriteError(f"unknown fix '{rule}'; known fixes: {', '.join(FIX_RULES)}")
    notes = _notes(root, schema)
    note = next((n for n in notes if n.path == path), None)
    if note is None:
        raise WriteError(f"no note at '{path}' that fixes apply to")
    if note.hash != version:
        raise WriteError(
            f"'{path}' changed since the fix was proposed (current version {note.hash}); "
            "list the fixes again"
        )
    change = _change(note, rule, schema, _spellings(notes, schema))
    if change is None:
        raise WriteError(f"the '{rule}' fix does not apply to '{path}'")
    description, update = change
    return update_note(root, schema, path, version, f"fix {rule}: {description}", **update)


def _notes(root: Path, schema: Schema) -> list[Note]:
    files = list_files(root, schema.ignore)
    return [
        parse_note(p, (root / p).read_bytes())
        for p in files
        if p.endswith(".md") and not schema.is_raw(p)
    ]


def _spellings(notes: list[Note], schema: Schema) -> dict[str, str]:
    """Map each folded tag to its most used spelling."""
    counts = Counter(t for n in notes for t in n.tags if t not in schema.tag_aliases)
    best: dict[str, str] = {}
    for tag in sorted(counts, key=lambda t: (-counts[t], t)):
        best.setdefault(fold_tag(tag), tag)
    return best


def _change(
    note: Note, rule: str, schema: Schema, spellings: dict[str, str]
) -> tuple[str, dict] | None:
    """Return a description and `update_note` arguments for one fix, or None."""
    if FIX_RULES[rule] in schema.disabled_rules or schema.is_entry(note.path):
        return None
    if rule == "hard-wrap":
        if not is_hard_wrapped(note.body):
            return None
        return "join hard-wrapped paragraphs", {"body": unwrap(note.body)}
    if note.frontmatter_error:
        return None
    if rule == "missing-type":
        match = schema.rule_for(note.path)
        if match is None or not match[1].type or (note.frontmatter or {}).get("type"):
            return None
        return f"set type to '{match[1].type}'", {"frontmatter": {"type": match[1].type}}
    if rule == "tag-alias":
        mapping = schema.tag_aliases
    else:
        mapping = {
            t: spellings.get(fold_tag(t), t)
            for t in note.frontmatter_tags
            if t not in schema.tag_aliases
        }
    # Only frontmatter tags are rewritten: inline #tags stay as the user wrote them.
    renamed = {t: mapping[t] for t in note.frontmatter_tags if mapping.get(t, t) != t}
    if not renamed:
        return None
    tags = list(dict.fromkeys(mapping.get(t, t) for t in note.frontmatter_tags))
    description = ", ".join(f"tag '{old}' to '{new}'" for old, new in renamed.items())
    return f"change {description}", {"frontmatter": {"tags": tags}}


def _diff(path: str, old: bytes, new: bytes) -> str:
    lines = difflib.unified_diff(
        old.decode("utf-8", errors="replace").splitlines(keepends=True),
        new.decode("utf-8", errors="replace").splitlines(keepends=True),
        f"a/{path}",
        f"b/{path}",
    )
    return "".join(lines)
