import os

import pytest

from gideon.index import VaultIndex

NOTE = "---\ntitle: {title}\ntype: {type}\nstatus: {status}\ntags: [{tags}]\n---\n{body}\n"


@pytest.fixture
def index_for(make_vault, tmp_path, monkeypatch):
    """Open a synced index for a vault built from files, with the cache in tmp_path."""
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    opened = []

    def build(files: dict[str, str]) -> VaultIndex:
        index = VaultIndex(make_vault(files))
        index.sync()
        opened.append(index)
        return index

    yield build
    for index in opened:
        index.close()


SAMPLE = {
    "ideas/cache.md": NOTE.format(
        title="Cache layer",
        type="idea",
        status="seed",
        tags="infra, perf",
        body="A decisão: usar Redis.",
    ),
    "projects/api.md": NOTE.format(
        title="API", type="project", status="active", tags="infra", body="Links to [[cache]]."
    ),
    "projects/old.md": NOTE.format(
        title="Old", type="project", status="done", tags="legacy", body="Redis was dropped."
    ),
}


def test_search_ignores_accents_and_case(index_for):
    """Users type without accents; notes in Portuguese have them."""
    hits = index_for(SAMPLE).search("DECISAO redis")
    assert [h["path"] for h in hits] == ["ideas/cache.md"]
    assert "**decisão**" in hits[0]["snippet"].lower()


def test_search_filters_narrow_results(index_for):
    """Filters must combine with the text query, not replace it."""
    index = index_for(SAMPLE)
    assert {h["path"] for h in index.search("redis")} == {"ideas/cache.md", "projects/old.md"}
    assert [h["path"] for h in index.search("redis", type="project")] == ["projects/old.md"]
    assert [h["path"] for h in index.search("redis", status="seed")] == ["ideas/cache.md"]
    assert [h["path"] for h in index.search("redis", tag="#legacy")] == ["projects/old.md"]
    assert [h["path"] for h in index.search("redis", folder="ideas/")] == ["ideas/cache.md"]


def test_search_treats_query_syntax_as_text(index_for):
    """Agents send arbitrary text; FTS5 operators or stray quotes must not raise."""
    index = index_for(SAMPLE)
    for query in ['"unbalanced', "redis -cache", "NOT AND OR", "*", "col:redis", "(redis"]:
        index.search(query)
    assert index.search("   ") == []


def test_sync_picks_up_edits_and_deletions(index_for):
    """The index must never serve notes that changed or vanished on disk."""
    index = index_for(SAMPLE)
    note = index.root / "projects/old.md"
    note.write_text(
        NOTE.format(title="Old", type="project", status="done", tags="x", body="Kafka now.")
    )
    os.utime(note, ns=(1, 1))  # force a different mtime even on coarse filesystems
    (index.root / "ideas/cache.md").unlink()
    assert index.sync() == {"changed": 1, "removed": 1}
    assert index.search("redis") == []
    assert [h["path"] for h in index.search("kafka")] == ["projects/old.md"]


def test_unchanged_files_are_not_reread(index_for):
    """Re-reading the whole vault on every call would be slow on large vaults."""
    assert index_for(SAMPLE).sync() == {"changed": 0, "removed": 0}


def test_backlinks_follow_resolution_changes(index_for):
    """A new file can change what an existing link resolves to; backlinks must follow."""
    index = index_for(SAMPLE)
    assert index.backlinks("ideas/cache.md") == ["projects/api.md"]
    (index.root / "projects/cache.md").write_text("closer match")
    index.sync()
    assert index.backlinks("projects/cache.md") == ["projects/api.md"]
    assert index.backlinks("ideas/cache.md") == []


def test_list_notes_and_stats(index_for):
    """Listing and counts give agents a map of the vault before they search."""
    index = index_for(SAMPLE)
    assert [n["path"] for n in index.list_notes(type="project")] == [
        "projects/api.md",
        "projects/old.md",
    ]
    stats = index.stats()
    assert stats["folder"] == {"ideas": 1, "projects": 2}
    assert stats["tag"]["infra"] == 2


def test_index_lives_outside_the_vault(index_for, tmp_path):
    """A database inside a synced vault gets corrupted; the vault must stay untouched."""
    index = index_for(SAMPLE)
    assert sorted(p.name for p in index.root.rglob("*") if p.is_file()) == [
        "api.md",
        "cache.md",
        "old.md",
    ]
    assert list((tmp_path / "cache").glob("*.sqlite"))


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_cache_folder_is_private(index_for, tmp_path):
    """The index holds every note's text; other users of the machine must not read it."""
    index_for(SAMPLE)
    assert (tmp_path / "cache").stat().st_mode & 0o077 == 0


def test_tag_filter_finds_inline_tags(index_for):
    index = index_for({"a.md": "Text about #redis here.\n", "b.md": "Redis without a tag.\n"})
    assert [h["path"] for h in index.search("redis", tag="redis")] == ["a.md"]
    assert index.stats()["tag"] == {"redis": 1}


def test_index_from_an_older_version_is_rebuilt(index_for):
    index = index_for({"a.md": "Text.\n"})
    index._db.execute("PRAGMA user_version = 0")
    index._db.commit()
    reopened = VaultIndex(index.root)
    assert reopened.sync() == {"changed": 1, "removed": 0}
    reopened.close()
