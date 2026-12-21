"""Check a vault against its schema."""

import posixpath
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path
from typing import Literal

from gideon.schema import NAME_PATTERNS, Schema
from gideon.vault import LinkResolver, Note, list_files, parse_note

Severity = Literal["error", "warning"]

RULES: dict[str, Severity] = {
    "unknown-folder": "error",
    "invalid-frontmatter": "error",
    "missing-frontmatter": "error",
    "missing-field": "error",
    "type-mismatch": "error",
    "invalid-status": "error",
    "bad-filename": "error",
    "broken-link": "error",
    "tag-alias": "warning",
    "similar-tags": "warning",
    "orphan": "warning",
    "hard-wrap": "warning",
}

_HARD_WRAP_MIN_LINES = 3
_SIMILAR_TAG_RATIO = 0.85
_SIMILAR_TAG_MIN_LENGTH = 5
_SIMILAR_TAG_MAX_LENGTH = 64
_NOT_PROSE = re.compile(r"^\s*(#|\||>|```|~~~|<!--|---|\$\$)")
_LIST_ITEM = re.compile(r"^\s*([-*+]|\d+[.)])\s+")


@dataclass(frozen=True)
class Finding:
    """One problem found in the vault.

    Attributes:
        rule: Name of the check, a key of `RULES`.
        severity: `error` breaks the schema; `warning` is worth a look.
        path: The note concerned, or an empty string for vault-wide findings.
        message: What is wrong, in one sentence.
    """

    rule: str
    severity: Severity
    path: str
    message: str


def lint_vault(root: Path, schema: Schema) -> list[Finding]:
    """Check every note of a vault against its schema.

    Args:
        root: The vault root.
        schema: The vault's schema.

    Returns:
        Findings sorted by path, then rule, without the rules the schema disables.
    """
    files = list_files(root, schema.ignore)
    notes = [parse_note(p, (root / p).read_bytes()) for p in files if p.endswith(".md")]
    findings = list(_check_links_and_orphans(notes, files, schema))
    for note in notes:
        if not schema.is_raw(note.path):
            findings.extend(check_note(note, schema))
    if "similar-tags" not in schema.disabled_rules:
        findings.extend(_check_similar_tags(notes, schema))
    kept = [f for f in findings if f.rule not in schema.disabled_rules]
    return sorted(kept, key=lambda f: (f.path, list(RULES).index(f.rule), f.message))


def _finding(rule: str, path: str, message: str) -> Finding:
    return Finding(rule, RULES[rule], path, message)


def check_note(note: Note, schema: Schema) -> Iterator[Finding]:
    """Check one note against its folder rule, without vault-wide checks such as links.

    Args:
        note: The note to check.
        schema: The vault's schema.

    Yields:
        The note's findings, including rules the schema disables.
    """
    if is_hard_wrapped(note.body):
        yield _finding(
            "hard-wrap",
            note.path,
            "paragraphs are broken across lines mid-sentence; keep each paragraph on one line",
        )
    if schema.is_entry(note.path):
        return
    match = schema.rule_for(note.path)
    if match is None:
        folder = posixpath.dirname(note.path) or "."
        yield _finding(
            "unknown-folder", note.path, f"no folder rule in the schema covers '{folder}'"
        )
        return
    _, rule = match
    for tag in note.tags:
        if tag in schema.tag_aliases:
            yield _finding(
                "tag-alias", note.path, f"tag '{tag}' should be '{schema.tag_aliases[tag]}'"
            )
    if rule.naming != "any":
        stem = posixpath.basename(note.path).split(".", 1)[0]
        if not NAME_PATTERNS[rule.naming].match(stem):
            example = (
                "my-note.md" if rule.naming == "slug" else "2026-01-31.md or 2026-01-31-topic.md"
            )
            yield _finding("bad-filename", note.path, f"file name should look like {example}")
    if note.frontmatter_error:
        yield _finding("invalid-frontmatter", note.path, note.frontmatter_error)
        return
    required = schema.required_for(rule)
    fm = note.frontmatter
    if fm is None:
        if required or rule.status:
            yield _finding("missing-frontmatter", note.path, "note has no frontmatter")
        return
    missing = [field for field in required if fm.get(field) in (None, "", [])]
    if missing:
        yield _finding("missing-field", note.path, f"missing {', '.join(missing)}")
    if rule.type and fm.get("type") not in (None, "") and str(fm["type"]) != rule.type:
        yield _finding(
            "type-mismatch", note.path, f"type is '{fm['type']}', expected '{rule.type}'"
        )
    if rule.status and str(fm.get("status")) not in rule.status:
        found = f"'{fm['status']}'" if fm.get("status") else "missing"
        yield _finding(
            "invalid-status", note.path, f"status is {found}; allowed: {', '.join(rule.status)}"
        )


def _check_links_and_orphans(
    notes: list[Note], files: list[str], schema: Schema
) -> Iterator[Finding]:
    resolver = LinkResolver(files)
    inbound: Counter[str] = Counter()
    for note in notes:
        for target in note.links:
            resolved = resolver.resolve(target, note.path)
            if resolved is None:
                if not schema.is_raw(note.path):
                    yield _finding("broken-link", note.path, f"link to '{target}' does not resolve")
            elif resolved != note.path:
                inbound[resolved] += 1
    for note in notes:
        if inbound[note.path] == 0 and not (schema.is_raw(note.path) or schema.is_entry(note.path)):
            yield _finding("orphan", note.path, "no other note links here")


def _check_similar_tags(notes: list[Note], schema: Schema) -> Iterator[Finding]:
    counts = Counter(tag for n in notes if not schema.is_raw(n.path) for tag in n.tags)
    # Compare only tags that share a spelling once one character is dropped, instead of every
    # pair: at the similarity threshold, tags shorter than ~14 characters differ by one edit.
    buckets: dict[str, list[str]] = defaultdict(list)
    for tag in sorted(t for t in counts if t not in schema.tag_aliases):
        folded = fold_tag(tag)
        keys = {folded}
        # A long tag would make as many copies of itself as it has characters.
        if _SIMILAR_TAG_MIN_LENGTH <= len(folded) <= _SIMILAR_TAG_MAX_LENGTH:
            keys.update(folded[:i] + folded[i + 1 :] for i in range(len(folded)))
        for key in keys:
            buckets[key].append(tag)
    pairs = {pair for bucket in buckets.values() for pair in combinations(bucket, 2)}
    for a, b in sorted(pairs):
        if _tags_look_alike(a, b):
            rare, common = sorted((a, b), key=lambda t: (counts[t], t))
            yield _finding(
                "similar-tags",
                "",
                f"tags '{rare}' ({counts[rare]} notes) and '{common}' ({counts[common]} notes) "
                f"look alike; map one to the other in tag_aliases if they mean the same",
            )


def _tags_look_alike(a: str, b: str) -> bool:
    na, nb = fold_tag(a), fold_tag(b)
    if na == nb:
        return True
    if min(len(na), len(nb)) < _SIMILAR_TAG_MIN_LENGTH:
        return False
    return SequenceMatcher(None, na, nb).ratio() >= _SIMILAR_TAG_RATIO


def fold_tag(tag: str) -> str:
    """Spell a tag the way similar-tags compares it: case, accents, and punctuation dropped."""
    decomposed = unicodedata.normalize("NFKD", tag.casefold())
    return "".join(c for c in decomposed if c.isalnum())


def is_hard_wrapped(body: str) -> bool:
    """Tell whether lint reports a body as hard-wrapped."""
    return len(_hard_wrap_joins(body.splitlines())) >= _HARD_WRAP_MIN_LINES


def unwrap(body: str) -> str:
    """Join the lines that lint reports as hard-wrapped back into their paragraphs.

    Args:
        body: Markdown text.

    Returns:
        The text with each wrapped paragraph on one line; everything else unchanged.
    """
    lines = body.split("\n")
    joins = _hard_wrap_joins(lines)
    out: list[str] = []
    for i, line in enumerate(lines):
        if i in joins:
            out[-1] = out[-1].rstrip() + " " + line.strip()
        else:
            out.append(line)
    return "\n".join(out)


def _hard_wrap_joins(lines: list[str]) -> set[int]:
    """Return the indices of lines that continue the previous line's sentence."""
    joins, previous, in_code = set(), "", False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            in_code = not in_code
            previous = ""
            continue
        if in_code or not line.strip() or _NOT_PROSE.match(line):
            previous = ""
            continue
        is_continuation = not _LIST_ITEM.match(line) and line.lstrip()[:1].islower()
        if (
            previous
            and is_continuation
            and not previous.rstrip().endswith((".", ":", ";", "!", "?"))
        ):
            joins.add(i)
        previous = line
    return joins
