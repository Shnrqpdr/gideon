import datetime

import pytest

from gideon.lint import lint_vault
from gideon.schema import load_schema
from gideon.vault import parse_note
from gideon.write import WriteError, create_note

SCHEMA = """\
version: 1
required_fields: [title, tags]
ignore: [private]
folders:
  ideas: {type: idea, status: [seed, done], naming: slug}
  daily: {required_fields: [], naming: date}
"""
IDEA = {"type": "idea", "status": "seed", "tags": ["infra"]}


@pytest.fixture
def vault(make_vault):
    return make_vault(
        {
            ".gideon/schema.yaml": SCHEMA,
            "ideas/queue.md": "---\ntitle: Queue\ntype: idea\nstatus: seed\ntags: [x]\n---\n"
            "See [[cache-layer]].\n",
        }
    )


def create(vault, folder="ideas", title="Cache Layer", frontmatter=IDEA, body="See [[queue]]."):
    return create_note(vault, load_schema(vault), folder, title, frontmatter, body)


def test_created_note_passes_lint(vault):
    """A note written by Gideon must never be one lint then reports as broken."""
    written = create(vault)
    assert written.path == "ideas/cache-layer.md"
    assert written.version == parse_note(written.path, (vault / written.path).read_bytes()).hash
    errors = [f for f in lint_vault(vault, load_schema(vault)) if f.severity == "error"]
    assert errors == []


def test_frontmatter_keeps_order_and_title_is_filled(vault):
    """Users read these files in Obsidian, so fields stay in the order the agent gave."""
    create(vault, frontmatter={"type": "idea", "date": "2026-01-31", **IDEA})
    text = (vault / "ideas/cache-layer.md").read_text()
    assert text.startswith("---\ntype: idea\ndate: 2026-01-31\nstatus: seed\n")
    assert "title: Cache Layer" in text


def test_date_folder_names_the_file_by_date(vault):
    """Folders with date naming get YYYY-MM-DD-slug names."""
    written = create(vault, folder="daily", title="Kick-off!", frontmatter={}, body="Notes.")
    assert written.path == f"daily/{datetime.date.today().isoformat()}-kick-off.md"
    assert (vault / written.path).read_text() == "# Kick-off!\n\nNotes.\n"


@pytest.mark.parametrize(
    ("folder", "frontmatter", "body", "message"),
    [
        ("ideas", {**IDEA, "type": "project"}, "", "expected 'idea'"),
        ("ideas", {**IDEA, "status": "wip"}, "", "allowed: seed, done"),
        ("ideas", {"type": "idea", "status": "seed"}, "", "missing tags"),
        ("ideas", IDEA, "See [[nowhere]].", "'nowhere' does not resolve"),
        ("loose", IDEA, "", "no folder rule"),
        ("../outside", IDEA, "", "outside the vault"),
        (".gideon", IDEA, "", "hidden"),
        ("private", IDEA, "", "ignored"),
        ("Private", IDEA, "", "ignored"),
        ("private.", IDEA, "", "hidden"),
        ("ideas/private ", IDEA, "", "hidden"),
        ("private:x", IDEA, "", "hidden"),
        ("PRIVAT~1", IDEA, "", "hidden"),
    ],
)
def test_schema_violations_are_refused_without_writing(vault, folder, frontmatter, body, message):
    """An agent must not be able to add a note that breaks the vault's rules."""
    before = sorted(vault.rglob("*"))
    with pytest.raises(WriteError, match=message):
        create(vault, folder=folder, frontmatter=frontmatter, body=body)
    assert sorted(vault.rglob("*")) == before
    assert not (vault.parent / "outside").exists()


def test_existing_file_is_never_overwritten(vault):
    """A name collision must not destroy the user's note, whatever its casing."""
    original = (vault / "ideas/queue.md").read_bytes()
    with pytest.raises(WriteError, match="already exists"):
        create(vault, title="QUEUE")
    assert (vault / "ideas/queue.md").read_bytes() == original
