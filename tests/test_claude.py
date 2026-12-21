import json
import re
import sys
import time

import pytest
from mcp import Client

from gideon import server
from gideon.claude import find_memory, find_session, ingested, list_memories, list_sessions
from gideon.server import create_server
from gideon.vault import parse_note

MEMORY = "---\nname: {name}\ndescription: {description}\nmetadata:\n  type: project\n---\n{body}\n"


@pytest.fixture
def home(tmp_path):
    """A Claude Code folder with memories in two projects."""
    root = tmp_path / "claude"
    files = {
        "projects/-home-ana-alpha/memory/MEMORY.md": "- [Deploy](deploy.md)\n",
        "projects/-home-ana-alpha/memory/deploy.md": MEMORY.format(
            name="deploy", description="How alpha ships", body="Tag main."
        ),
        "projects/-home-ana-alpha/memory/broken.md": "---\nname: [unclosed\n---\nStill text.\n",
        "projects/-home-ana-beta/memory/style.md": "---\ntype: feedback\n---\nShort PRs.\n",
        "projects/-home-ana-beta/session.jsonl": "{}\n",
    }
    for rel, content in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    return root


def test_lists_memories_of_every_project(home, tmp_path):
    """Memories from several projects are listed; the index file and missing homes are not."""
    memories = list_memories([home, tmp_path / "missing"])
    assert [m.id for m in memories] == [
        "claude-memory:-home-ana-alpha/broken.md",
        "claude-memory:-home-ana-alpha/deploy.md",
        "claude-memory:-home-ana-beta/style.md",
    ]
    deploy = memories[1]
    assert (deploy.name, deploy.type) == ("deploy", "project")
    assert deploy.description == "How alpha ships"
    assert memories[2].type == "feedback"


def test_malformed_memory_falls_back_to_its_file_name(home):
    broken = find_memory([home], "claude-memory:-home-ana-alpha/broken.md")
    assert broken is not None
    assert (broken.name, broken.description, broken.type) == ("broken", "", None)


def test_filters_by_project(home):
    assert [m.name for m in list_memories([home], "-home-ana-beta")] == ["style"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlinks_out_of_the_home_are_not_listed(home, tmp_path):
    secret = tmp_path / "secret.md"
    secret.write_text("password")
    (home / "projects/-home-ana-beta/memory/leak.md").symlink_to(secret)
    assert "leak" not in [m.name for m in list_memories([home])]


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_memory_tools_read_only_listed_files(home, make_vault, tmp_path, monkeypatch):
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(server, "SYNC_INTERVAL_SECONDS", 0)
    async with Client(create_server(make_vault({}), claude_homes=[home])) as client:
        listed = (await client.call_tool("list_memories", {})).structured_content["memories"]
        assert len(listed) == 3
        read = (
            await client.call_tool("read_memory", {"id": "claude-memory:-home-ana-alpha/deploy.md"})
        ).structured_content
        assert read["body"].strip() == "Tag main."
        assert read["frontmatter"]["name"] == "deploy"
        result = await client.call_tool(
            "read_memory", {"id": "claude-memory:-home-ana-alpha/../../../secret.md"}
        )
        assert result.is_error


def _line(record: dict) -> str:
    return json.dumps(record) + "\n"


def _msg(role: str, content, at: str, **extra) -> str:
    return _line(
        {
            "type": role,
            "timestamp": at,
            "cwd": "/home/ana/alpha",
            "gitBranch": "main",
            "message": {"role": role, "content": content},
            **extra,
        }
    )


TRANSCRIPT = "".join(
    [
        _line({"type": "permission-mode", "permissionMode": "auto"}),
        "{not json\n",
        _line({"type": "some-future-record", "payload": [1, 2]}),
        _line(["a", "list"]),
        _msg("user", "<command-name>/clear</command-name>", "2026-01-01T09:00:00Z"),
        _msg(
            "user",
            "Plan the cache layer.<system-reminder>hidden</system-reminder>",
            "2026-01-01T10:00:00Z",
        ),
        _msg(
            "assistant",
            [
                {"type": "thinking", "thinking": "private"},
                {"type": "text", "text": "Use Redis."},
                {"type": "tool_use", "name": "Bash", "input": {}},
            ],
            "2026-01-01T10:01:00Z",
        ),
        _msg("user", [{"type": "tool_result", "content": "ok"}], "2026-01-01T10:02:00Z"),
        _msg("user", "meta", "2026-01-01T10:03:00Z", isMeta=True),
        _msg(
            "assistant",
            [{"type": "text", "text": "side"}],
            "2026-01-01T10:04:00Z",
            isSidechain=True,
        ),
        _line({"type": "ai-title", "aiTitle": "Cache layer"}),
        _msg("assistant", "Done.", "2026-01-01T11:00:00Z"),
    ]
)


@pytest.fixture
def sessions_home(home):
    (home / "projects/-home-ana-alpha/s1.jsonl").write_text(TRANSCRIPT)
    (home / "projects/-home-ana-alpha/empty.jsonl").write_text("garbage\n")
    (home / "projects/-home-ana-beta/session.jsonl").write_text(
        _msg("user", "Hello", "2026-02-01T08:00:00Z")
        + _line({"type": "custom-title", "customTitle": "Mine"})
    )
    return home


def test_session_reads_as_clean_text(sessions_home):
    """Tool calls, thinking, meta, sidechains, commands, and broken lines are dropped."""
    session = find_session([sessions_home], "claude-session:s1")
    assert session is not None
    assert [(m.role, m.text) for m in session.messages] == [
        ("user", "Plan the cache layer."),
        ("assistant", "Use Redis."),
        ("assistant", "Done."),
    ]
    assert (session.title, session.cwd, session.branch) == (
        "Cache layer",
        "/home/ana/alpha",
        "main",
    )
    assert (session.started, session.ended) == ("2026-01-01T10:00:00Z", "2026-01-01T11:00:00Z")


def test_sessions_are_listed_newest_first_without_empty_ones(sessions_home):
    assert [s.title for s in list_sessions([sessions_home])] == ["Mine", "Cache layer"]
    assert [s.id for s in list_sessions([sessions_home], "-home-ana-alpha")] == [
        "claude-session:s1"
    ]


def test_large_transcript_reads_in_under_a_second(tmp_path):
    folder = tmp_path / "projects" / "big"
    folder.mkdir(parents=True)
    filler = _line({"type": "tool-noise", "blob": "x" * 2000})
    turn = _msg("user", "question " * 50, "2026-01-01T10:00:00Z") + filler * 3
    (folder / "big.jsonl").write_text(turn * 1500)  # about 10 MB
    began = time.perf_counter()
    session = find_session([tmp_path], "claude-session:big")
    assert time.perf_counter() - began < 1
    assert session is not None and len(session.messages) == 1500


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_read_session_pages_messages(sessions_home, make_vault, tmp_path, monkeypatch):
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    async with Client(create_server(make_vault({}), claude_homes=[sessions_home])) as client:
        listed = await client.call_tool("list_sessions", {"since": "2026-01-15"})
        assert [s["title"] for s in listed.structured_content["sessions"]] == ["Mine"]
        page = await client.call_tool("read_session", {"id": "claude-session:s1", "limit": 2})
        content = page.structured_content
        assert [m["index"] for m in content["messages"]] == [0, 1]
        assert content["next_start"] == 2
        assert content["session"]["messages"] == 3
        missing = await client.call_tool("read_session", {"id": "claude-session:../x"})
        assert missing.is_error


def test_ingested_keeps_the_most_messages_filed():
    notes = [
        parse_note("a.md", b"---\nsources: [claude-session:s1@1, 'claude-memory:p/m.md']\n---\n"),
        parse_note("b.md", b"---\nsources: claude-session:s1@2\n---\n"),
        parse_note("c.md", b"---\nsources: [claude-session:s2, 7]\n---\n"),
        parse_note("d.md", b"no frontmatter"),
    ]
    assert ingested(notes) == {
        "claude-session:s1": 2,
        "claude-memory:p/m.md": float("inf"),
        "claude-session:s2": float("inf"),
    }


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_new_sources_leave_out_what_notes_cite(
    sessions_home, make_vault, tmp_path, monkeypatch
):
    """Filing a source removes it from the listing, so ingesting twice adds no duplicates."""
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(server, "SYNC_INTERVAL_SECONDS", 0)
    vault = make_vault({".gideon/schema.yaml": "version: 1\nfolders:\n  notes: {}\n"})
    async with Client(create_server(vault, claude_homes=[sessions_home])) as client:

        async def new() -> dict:
            return (await client.call_tool("list_new_sources", {})).structured_content

        before = await new()
        assert len(before["memories"]) == 3
        assert {s["id"]: s["from_message"] for s in before["sessions"]} == {
            "claude-session:session": 0,
            "claude-session:s1": 0,
        }
        sources = [
            "claude-memory:-home-ana-beta/style.md",
            "claude-session:s1@2",
            "claude-session:session",
        ]
        created = await client.call_tool(
            "create_note",
            {
                "folder": "notes",
                "title": "Cache layer",
                "body": "Use Redis.",
                "summary": "filed a session",
                "frontmatter": {"sources": sources},
            },
        )
        assert not created.is_error
        after = await new()
        assert len(after["memories"]) == 2
        # Only the third message of s1 is not filed yet.
        assert [(s["id"], s["from_message"]) for s in after["sessions"]] == [
            ("claude-session:s1", 2)
        ]


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_ingest_prompt_files_notes_that_pass_lint_and_cite_sources(
    sessions_home, make_vault, tmp_path, monkeypatch
):
    """Following the prompt's steps with the real tools files each source once."""
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(server, "SYNC_INTERVAL_SECONDS", 0)
    schema = "version: 1\nfolders:\n  notes: {type: note, naming: slug}\n"
    vault = make_vault({".gideon/schema.yaml": schema})
    async with Client(create_server(vault, claude_homes=[sessions_home])) as client:
        prompt = await client.get_prompt("ingest_sessions", {"project": "-home-ana-alpha"})
        text = prompt.messages[0].content.text
        tools = {t.name for t in (await client.list_tools()).tools}
        fields = {"from_message", "next_start"}
        assert set(re.findall(r"\b([a-z]+_[a-z_]+)\b", text)) - fields <= tools
        assert 'list_new_sources with project "-home-ana-alpha"' in text

        new = await client.call_tool("list_new_sources", {"project": "-home-ana-alpha"})
        session = new.structured_content["sessions"][0]
        read = await client.call_tool(
            "read_session", {"id": session["id"], "start": session["from_message"]}
        )
        filed = len(read.structured_content["messages"])
        created = await client.call_tool(
            "create_note",
            {
                "folder": "notes",
                "title": "Cache layer",
                "body": "## Decisions\n\n- Use Redis.\n",
                "summary": "Filed a Claude Code session.",
                "frontmatter": {"type": "note", "sources": [f"{session['id']}@{filed}"]},
            },
        )
        assert not created.is_error
        report = (await client.call_tool("lint_vault", {})).structured_content
        assert report["errors"] == 0
        again = await client.call_tool("list_new_sources", {"project": "-home-ana-alpha"})
        assert again.structured_content["sessions"] == []
