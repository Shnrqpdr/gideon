import datetime
from concurrent.futures import ThreadPoolExecutor

import pytest

from gideon.lint import lint_vault
from gideon.schema import load_schema
from gideon.vault import parse_note
from gideon.write import (
    LOG_PATH,
    WriteError,
    create_note,
    log_write,
    recent_writes,
    update_note,
)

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
    return create_note(vault, load_schema(vault), folder, title, frontmatter, body, "From a chat.")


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


STYLED = (
    "---\n"
    "title: Queue  # chosen by hand\n"
    "type: idea\n"
    "status: seed\n"
    "tags:\n"
    "- x\n"
    "- y\n"
    "---\n"
    "Intro.\n"
    "\n"
    "## Log\n"
    "\n"
    "- first\n"
    "\n"
    "## Next\n"
    "\n"
    "Later.\n"
)


@pytest.fixture
def styled(vault):
    (vault / "ideas/queue.md").write_text(STYLED)
    return vault


def update(vault, base=None, **changes):
    path = vault / "ideas/queue.md"
    base = base or parse_note("ideas/queue.md", path.read_bytes()).hash
    summary = changes.pop("summary", "Tidy up.")
    written = update_note(vault, load_schema(vault), "ideas/queue.md", base, summary, **changes)
    assert written.version == parse_note(written.path, path.read_bytes()).hash
    return path.read_text()


def test_stale_version_never_overwrites(styled):
    """An edit the user made in Obsidian after the agent read the note must survive."""
    with pytest.raises(WriteError, match="changed since you read it"):
        update(styled, base="0" * 64, body="Agent text.")
    assert (styled / "ideas/queue.md").read_text() == STYLED


def test_replace_body_keeps_frontmatter_bytes(styled):
    text = update(styled, body="New body.")
    assert text == STYLED.split("Intro.")[0] + "New body.\n"


def test_append_to_section_continues_its_list(styled):
    """Agents keep logs in a section; the entry goes there, not at the end of the note."""
    text = update(styled, append="- second", section="Log")
    assert "## Log\n\n- first\n- second\n\n## Next\n" in text


def test_append_creates_missing_section_at_the_end(styled):
    text = update(styled, append="A question.", section="Questions")
    assert text.endswith("Later.\n\n## Questions\n\nA question.\n")


def test_patch_frontmatter_keeps_other_lines_as_written(styled):
    """Users' comments and list style survive; only patched keys change."""
    text = update(styled, frontmatter={"status": "done", "type": None, "tags": ["z"], "by": "ai"})
    header = text.split("---\n")[1]
    assert header == "title: Queue  # chosen by hand\nstatus: done\ntags:\n- z\nby: ai\n"


def test_line_endings_and_bom_are_kept(vault):
    """Notes written on Windows must not be rewritten line by line."""
    path = vault / "ideas/queue.md"
    path.write_bytes(b"\xef\xbb\xbf" + STYLED.replace("\n", "\r\n").encode())
    update(vault, append="- second", section="Log")
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf---\r\n")
    assert b"- second\r\n" in data
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_update_that_adds_schema_errors_is_refused(styled):
    """An update must not break a rule the note followed before."""
    with pytest.raises(WriteError, match="allowed: seed, done"):
        update(styled, frontmatter={"status": "wip"})
    assert (styled / "ideas/queue.md").read_text() == STYLED


def test_existing_errors_do_not_block_unrelated_updates(vault):
    """A note that was already broken can still get a log entry."""
    path = vault / "ideas/queue.md"
    path.write_text(STYLED.replace("status: seed", "status: wip"))
    assert "- second" in update(vault, append="- second", section="Log")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({}, "nothing to update"),
        ({"body": "a", "append": "b"}, "not both"),
        ({"section": "Log"}, "needs append"),
    ],
)
def test_ambiguous_updates_are_refused(styled, changes, message):
    with pytest.raises(WriteError, match=message):
        update(styled, **changes)


def test_every_write_adds_one_log_entry(styled):
    """Users read the log to see what agents changed, so each write must be there once."""
    create(styled)
    update(styled, append="- second", section="Log", summary="Log the\nsecond step.")
    with pytest.raises(WriteError):
        update(styled, base="0" * 64, body="x")
    assert recent_writes(styled)[0].endswith("] create | ideas/cache-layer.md: From a chat.")
    assert recent_writes(styled)[1].endswith("] update | ideas/queue.md: Log the second step.")
    assert len(recent_writes(styled)) == 2


def test_blank_summary_is_refused_before_writing(styled):
    with pytest.raises(WriteError, match="summary is required"):
        update(styled, body="x", summary="  ")
    assert (styled / "ideas/queue.md").read_text() == STYLED


def test_concurrent_log_writers_never_interleave(vault):
    """Two servers on one vault must not corrupt each other's entries."""
    with ThreadPoolExecutor(8) as pool:
        for i in range(400):
            pool.submit(log_write, vault, "update", f"n/{i}.md", "x" * 2000)
    text = (vault / LOG_PATH).read_text()
    entries = text.split("\n\n## ")
    assert len(entries) == 400
    assert len(recent_writes(vault, limit=1000)) >= 1
    assert all(e.endswith("x" * 2000) for e in text.rstrip("\n").split("\n\n")[1::2])


@pytest.mark.parametrize("link", ["log", "folder"])
def test_symlinked_log_is_refused_before_writing(styled, tmp_path, link):
    """A shared vault must not turn the log into a way to append to files outside it."""
    target = tmp_path / "outside"
    target.mkdir()
    (target / "log.md").write_text("keep")
    gideon = styled / ".gideon"
    if link == "log":
        (gideon / "log.md").symlink_to(target / "log.md")
    else:
        (target / "schema.yaml").write_text(SCHEMA)
        for child in gideon.iterdir():
            child.unlink()
        gideon.rmdir()
        gideon.symlink_to(target)
    with pytest.raises(WriteError, match="symlink"):
        update(styled, body="x")
    assert (target / "log.md").read_text() == "keep"
    assert (styled / "ideas/queue.md").read_text() == STYLED
    assert recent_writes(styled) == []


def test_symlink_at_temporary_name_is_not_followed(styled, tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("keep")
    (styled / "ideas/.queue.md.gideon-tmp").symlink_to(victim)
    update(styled, body="x")
    assert victim.read_text() == "keep"
