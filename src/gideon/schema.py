"""Load and infer a vault's schema, the rules in `.gideon/schema.yaml`."""

import posixpath
import re
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from gideon.vault import Note, in_folders

SCHEMA_PATH = ".gideon/schema.yaml"
# Gideon 1.x reads format version 1. A later format gets a new number, and Gideon then
# keeps reading every older version, converting it in memory.
SCHEMA_VERSION = 1
NAME_PATTERNS = {
    "slug": re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$"),
    "date": re.compile(r"^\d{4}-\d{2}-\d{2}(-[a-z0-9]+(-[a-z0-9]+)*)?$"),
}
# Share of notes that must agree before inference turns a habit into a rule.
_MAJORITY = 0.5
_REQUIRED_SHARE = 0.8
_NAMING_SHARE = 0.8


class SchemaError(Exception):
    """The schema file cannot be read or breaks the schema format."""


class FolderRule(BaseModel):
    """Rules for the notes in one folder and its subfolders.

    Attributes:
        type: Expected value of the `type` field, or None to skip the check.
        status: Allowed values of `status`; when set, `status` is required.
        required_fields: Frontmatter fields every note must have; None uses the vault default.
        naming: File name pattern: `slug` (kebab-case), `date` (YYYY-MM-DD, optionally
            followed by a slug), or `any`.
    """

    model_config = ConfigDict(extra="forbid")

    type: str | None = None
    status: list[str] | None = None
    required_fields: list[str] | None = None
    naming: Literal["slug", "date", "any"] = "any"


class Schema(BaseModel):
    """The rules a vault follows.

    Attributes:
        version: Format version of this file.
        required_fields: Frontmatter fields required by default.
        folders: Rules per folder path; `.` is the vault root. The deepest matching folder wins.
        raw: Folders of source material (transcripts, imports) exempt from note rules.
        ignore: Folders Gideon skips entirely.
        entry_files: File names that are entry points (README, AGENTS) rather than notes.
        tag_aliases: Tag that should be replaced, mapped to the tag to use instead.
        disabled_rules: Lint rules to skip.
    """

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    required_fields: list[str] = []
    folders: dict[str, FolderRule] = {}
    raw: list[str] = []
    ignore: list[str] = []
    entry_files: list[str] = ["README.md", "AGENTS.md"]
    tag_aliases: dict[str, str] = {}
    disabled_rules: list[str] = []

    @field_validator("folders")
    @classmethod
    def _normalize_folder_keys(cls, folders: dict[str, FolderRule]) -> dict[str, FolderRule]:
        return {key.strip("/") or ".": rule for key, rule in folders.items()}

    def rule_for(self, path: str) -> tuple[str, FolderRule] | None:
        """Find the rule of the deepest folder that contains a note.

        Args:
            path: Note path relative to the vault root.

        Returns:
            The folder key and its rule, or None when no folder rule covers the note.
        """
        folder = posixpath.dirname(path)
        while True:
            key = folder or "."
            if key in self.folders:
                return key, self.folders[key]
            if not folder:
                return None
            folder = posixpath.dirname(folder)

    def required_for(self, rule: FolderRule) -> list[str]:
        """Return the frontmatter fields a folder rule requires."""
        return self.required_fields if rule.required_fields is None else rule.required_fields

    def is_raw(self, path: str) -> bool:
        """Tell whether a note is source material, exempt from note rules."""
        return in_folders(path, self.raw)

    def is_entry(self, path: str) -> bool:
        """Tell whether a file is an entry point such as README.md."""
        return posixpath.basename(path) in self.entry_files


def parse_schema(text: str) -> Schema:
    """Read a schema from YAML text.

    Args:
        text: The content of a schema file.

    Returns:
        The schema.

    Raises:
        SchemaError: The text is not valid YAML or breaks the schema format.
    """
    try:
        data = yaml.safe_load(text) or {}
        version = data.get("version", 1) if isinstance(data, dict) else 1
        if isinstance(version, int) and version > SCHEMA_VERSION:
            raise SchemaError(
                f"{SCHEMA_PATH} has format version {version}, but this Gideon reads only "
                f"version {SCHEMA_VERSION}; upgrade Gideon"
            )
        return Schema.model_validate(data)
    except yaml.YAMLError as exc:
        raise SchemaError(f"{SCHEMA_PATH} is not valid YAML: {exc}") from exc
    except ValidationError as exc:
        problems = "\n".join(
            f"  {'.'.join(str(p) for p in err['loc']) or '(top level)'}: {err['msg']}"
            for err in exc.errors()
        )
        raise SchemaError(f"{SCHEMA_PATH} has problems:\n{problems}") from exc


def load_schema(root: Path) -> Schema | None:
    """Read the vault's schema file.

    Args:
        root: The vault root.

    Returns:
        The schema, or None when the vault has no schema file.

    Raises:
        SchemaError: The file is not valid YAML or breaks the schema format.
    """
    path = root / SCHEMA_PATH
    if not path.is_file():
        return None
    return parse_schema(path.read_text(encoding="utf-8"))


def dump_schema(schema: Schema) -> str:
    """Render a schema as YAML, leaving out fields at their default value."""
    data = {"version": schema.version, **schema.model_dump(exclude_defaults=True)}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def infer_schema(notes: Sequence[Note]) -> Schema:
    """Describe the rules a vault already follows, from its notes.

    Every top-level folder gets a rule, inferred from the notes directly inside it (or from
    its whole subtree when it holds none). A subfolder gets its own rule only when the
    parent's rule does not already describe its notes. Notes at the root get a `.` rule.

    Args:
        notes: Every note of the vault.

    Returns:
        A schema the user can review and save to `.gideon/schema.yaml`.
    """
    schema = Schema()
    notes = [n for n in notes if not schema.is_entry(n.path)]
    schema.required_fields = _common_keys([n for n in notes if n.frontmatter])
    folders = sorted({posixpath.dirname(n.path) for n in notes} - {""})
    all_folders = sorted(
        {"/".join(f.split("/")[: i + 1]) for f in folders for i in range(len(f.split("/")))}
    )

    def visit(folder: str, parent: FolderRule | None) -> None:
        subtree = [n for n in notes if n.path.startswith(folder + "/")]
        if not subtree:
            return
        direct = [n for n in subtree if posixpath.dirname(n.path) == folder]
        rule = _infer_rule(direct or subtree, schema.required_fields)
        if parent is not None and _covers(parent, rule):
            rule = parent
        else:
            schema.folders[folder] = rule
        for child in all_folders:
            if posixpath.dirname(child) == folder:
                visit(child, rule)

    at_root = [n for n in notes if "/" not in n.path]
    if at_root:
        schema.folders["."] = _infer_rule(at_root, schema.required_fields)
    for top in (f for f in all_folders if "/" not in f):
        visit(top, None)
    _promote_common_required(schema)
    return schema


def _promote_common_required(schema: Schema) -> None:
    """Make the field list most folders share the default, so folders only list exceptions."""
    effective = [schema.required_for(rule) for rule in schema.folders.values()]
    shared = Counter(tuple(fields) for fields in effective if fields)
    if not shared:
        return
    default = list(shared.most_common(1)[0][0])
    for rule, fields in zip(schema.folders.values(), effective, strict=True):
        rule.required_fields = None if fields == default else fields
    schema.required_fields = default


def _infer_rule(notes: list[Note], default_required: list[str]) -> FolderRule:
    with_fm = [n for n in notes if n.frontmatter]
    naming = _infer_naming([n.path for n in notes])
    if len(with_fm) < len(notes) * _MAJORITY:
        return FolderRule(required_fields=[], naming=naming)
    keys = _common_keys(with_fm)
    types = Counter(n.frontmatter.get("type") for n in with_fm if n.frontmatter.get("type"))
    top_type, count = types.most_common(1)[0] if types else (None, 0)
    statuses = [n.frontmatter["status"] for n in with_fm if n.frontmatter.get("status")]
    if len(statuses) >= len(with_fm) * _MAJORITY:
        keys = [key for key in keys if key != "status"]  # a status rule already requires it
    return FolderRule(
        type=str(top_type) if count >= len(with_fm) * _MAJORITY else None,
        status=sorted({str(s) for s in statuses})
        if len(statuses) >= len(with_fm) * _MAJORITY
        else None,
        required_fields=None if keys == default_required else keys,
        naming=naming,
    )


def _covers(parent: FolderRule, child: FolderRule) -> bool:
    same = (parent.type, parent.required_fields, parent.naming) == (
        child.type,
        child.required_fields,
        child.naming,
    )
    if parent.status is None or child.status is None:
        return same and parent.status == child.status
    return same and set(child.status) <= set(parent.status)


def _common_keys(notes: list[Note]) -> list[str]:
    counts = Counter(key for n in notes for key in n.frontmatter or {})
    return [key for key, count in counts.most_common() if count >= len(notes) * _REQUIRED_SHARE]


def _infer_naming(paths: list[str]) -> Literal["slug", "date", "any"]:
    stems = [posixpath.basename(p).split(".", 1)[0] for p in paths]
    for name in ("date", "slug"):
        if sum(bool(NAME_PATTERNS[name].match(s)) for s in stems) >= len(stems) * _NAMING_SHARE:
            return name
    return "any"
