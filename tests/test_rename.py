import pytest

from gideon.cli import main
from gideon.lint import lint_vault
from gideon.schema import load_schema
from gideon.write import LOG_PATH, WriteError, rename_note

SCHEMA = """\
version: 1
disabled_rules: [orphan]
folders:
  .: {}
  ideas: {naming: slug}
  archive: {}
"""
LINKS = (
    "[[cache]] and [[cache|the cache]] and [[ideas/cache#Design]] and ![[cache]]\n"
    "| col |\n|---|\n| [[cache\\\\|alias]] |\n"
    "[md](ideas/cache.md#design) and `[[cache]]` in code\n"
)


@pytest.fixture
def vault(make_vault):
    return make_vault(
        {
            ".gideon/schema.yaml": SCHEMA,
            "index.md": "---\nlinks: '[[cache]]'\n---\n" + LINKS,
            "ideas/cache.md": "See [queue](queue.md) and [[queue]].\n",
            "ideas/queue.md": "Back to [[cache]].\n",
        }
    )


def rename(vault, old="ideas/cache.md", new="archive/redis-cache"):
    return rename_note(vault, load_schema(vault), old, new, "Archived.")


def broken(vault):
    return [f for f in lint_vault(vault, load_schema(vault)) if f.rule == "broken-link"]


def test_rename_rewrites_every_link_form(vault):
    written = rename(vault)
    assert written.path == "archive/redis-cache.md"
    assert not (vault / "ideas/cache.md").exists()
    assert (vault / "index.md").read_text() == "---\nlinks: '[[cache]]'\n---\n" + (
        "[[redis-cache]] and [[redis-cache|the cache]] and [[archive/redis-cache#Design]] "
        "and ![[redis-cache]]\n| col |\n|---|\n| [[redis-cache\\\\|alias]] |\n"
        "[md](archive/redis-cache.md#design) and `[[cache]]` in code\n"
    )
    assert (vault / "ideas/queue.md").read_text() == "Back to [[redis-cache]].\n"
    assert broken(vault) == []


def test_moved_note_keeps_its_relative_links(vault):
    rename(vault)
    assert (vault / "archive/redis-cache.md").read_text() == (
        "See [queue](../ideas/queue.md) and [[queue]].\n"
    )


def test_rename_is_logged(vault):
    rename(vault)
    log = (vault / LOG_PATH).read_text()
    assert "rename | ideas/cache.md -> archive/redis-cache.md" in log
    assert "update | index.md" in log


def test_ambiguous_name_uses_the_full_path(vault):
    (vault / "archive/queue.md").parent.mkdir()
    (vault / "archive/queue.md").write_text("Another queue.\n")
    rename(vault, "ideas/cache.md", "ideas/queue-cache")
    rename(vault, "ideas/queue.md", "ideas/jobs")
    assert "[[jobs]]" in (vault / "ideas/queue-cache.md").read_text()
    rename(vault, "ideas/jobs.md", "archive/jobs-2")
    assert broken(vault) == []


@pytest.mark.parametrize(
    ("new", "error"),
    [
        ("ideas/queue", "already exists"),
        ("ideas/Queue", "already exists"),
        ("ideas/Bad Name", "file name"),
        (".gideon/x", "hidden"),
        ("../outside", "outside"),
        ("ideas/.hidden", "hidden or unsafe"),
        ("ideas/x:stream", "hidden or unsafe"),
        ("ideas/name.", "hidden or unsafe"),
    ],
)
def test_bad_target_is_refused_without_writing(vault, new, error):
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    with pytest.raises(WriteError, match=error):
        rename(vault, new=new)
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_cli_rename(vault, capsys):
    assert main(["rename", "ideas/cache.md", "archive/cache.md", "--vault", str(vault)]) == 0
    assert "archive/cache.md" in capsys.readouterr().out
    assert broken(vault) == []


def test_unrelated_links_are_left_alone(vault):
    (vault / "other.md").write_text("[q](queue.md)\n")
    rename(vault)
    assert (vault / "other.md").read_text() == "[q](queue.md)\n"
