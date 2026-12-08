"""Start a new vault from a template: a schema, its folders, and a README."""

from dataclasses import dataclass
from pathlib import Path

from gideon.schema import SCHEMA_PATH, FolderRule, Schema, dump_schema


@dataclass(frozen=True)
class Template:
    """A starting structure for a vault.

    Attributes:
        description: When to use it, in one line.
        schema: The rules the vault starts with.
        folders: What each folder holds, for the README.
    """

    description: str
    schema: Schema
    folders: dict[str, str]


TEMPLATES = {
    "minimal": Template(
        "One folder of notes with tags; grow the rules as habits form.",
        Schema(required_fields=["tags"], folders={"notes": FolderRule(naming="slug")}),
        {"notes": "Every note, named in kebab-case."},
    ),
    "para": Template(
        "Projects, areas, resources, and archive (the PARA method) for work and life notes.",
        Schema(
            required_fields=["tags"],
            folders={
                "inbox": FolderRule(required_fields=[]),
                "projects": FolderRule(
                    type="project", status=["active", "paused", "done"], naming="slug"
                ),
                "areas": FolderRule(type="area", naming="slug"),
                "resources": FolderRule(type="resource", naming="slug"),
                "archive": FolderRule(),
            },
        ),
        {
            "inbox": "Quick captures to sort later; no rules.",
            "projects": "Efforts with a goal and an end: `type: project` and a `status`.",
            "areas": "Responsibilities you keep up over time: `type: area`.",
            "resources": "Topics and reference material: `type: resource`.",
            "archive": "Anything finished or inactive, moved here as it was.",
        },
    ),
    "llm-wiki": Template(
        "Raw sources kept as imported, and a wiki an agent writes and links from them.",
        Schema(
            required_fields=["title", "tags", "sources"],
            folders={"wiki": FolderRule(naming="slug")},
            raw=["raw"],
            entry_files=["README.md", "AGENTS.md", "index.md"],
        ),
        {
            "raw": "Source material (articles, transcripts, exports), never edited; exempt "
            "from the rules.",
            "wiki": "Notes distilled from the sources, with `title`, `tags`, and the "
            "`sources` they came from.",
        },
    ),
}


class InitError(Exception):
    """The vault cannot be started there; nothing was written."""


def init_vault(root: Path, template: str) -> list[str]:
    """Write a template's schema, folders, and README into a folder.

    Args:
        root: The vault folder; created when missing.
        template: A key of `TEMPLATES`.

    Returns:
        The paths created, relative to the root.

    Raises:
        InitError: The template is unknown or the folder already has a schema.
    """
    if template not in TEMPLATES:
        raise InitError(f"unknown template '{template}'; choose one of: {', '.join(TEMPLATES)}")
    if (root / SCHEMA_PATH).exists():
        raise InitError(f"{root / SCHEMA_PATH} already exists; Gideon does not overwrite it")
    chosen = TEMPLATES[template]
    created = []
    (root / SCHEMA_PATH).parent.mkdir(parents=True, exist_ok=True)
    (root / SCHEMA_PATH).write_text(dump_schema(chosen.schema), encoding="utf-8")
    created.append(SCHEMA_PATH)
    for folder in chosen.folders:
        if not (root / folder).exists():
            (root / folder).mkdir()
            created.append(folder + "/")
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(_readme(template, chosen), encoding="utf-8")
        created.append("README.md")
    return created


def _readme(name: str, template: Template) -> str:
    rows = "\n".join(f"| `{folder}/` | {text} |" for folder, text in template.folders.items())
    required = ", ".join(f"`{f}`" for f in template.schema.required_fields)
    return (
        f"# Notes\n\nThis vault started from Gideon's `{name}` template. "
        f"{template.description}\n\n| Folder | Holds |\n|---|---|\n{rows}\n\n"
        f"Notes need these frontmatter fields unless their folder says otherwise: {required}. "
        f"The rules live in `{SCHEMA_PATH}`; edit them as your habits change, and run "
        "`gideon lint` to check the notes against them.\n"
    )
