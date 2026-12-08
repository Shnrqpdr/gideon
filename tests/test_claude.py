import sys

import pytest
from mcp import Client

from gideon import server
from gideon.claude import find_memory, list_memories
from gideon.server import create_server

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
        listed = (await client.call_tool("list_memories", {})).structured_content["result"]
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
