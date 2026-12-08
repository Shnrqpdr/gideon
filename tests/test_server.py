import re
import sys

import pytest
from mcp import Client, ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from gideon import server
from gideon.server import create_server

pytestmark = pytest.mark.anyio

NOTE = "---\ntitle: {title}\ntype: idea\nstatus: seed\ntags: [infra]\n---\n{body}\n"
VAULT = {
    ".gideon/schema.yaml": (
        "version: 1\nignore: [private]\nfolders:\n  ideas: {type: idea, naming: slug}\n"
    ),
    "private/diary.md": "secret",
    "ideas/cache-layer.md": NOTE.format(title="Cache layer", body="Use Redis. See [[queue]]."),
    "ideas/queue.md": NOTE.format(title="Queue", body="Kafka or SQS."),
    "loose/Bad Name.md": "outside every folder rule\n",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def vault(make_vault, tmp_path, monkeypatch):
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(server, "SYNC_INTERVAL_SECONDS", 0)
    return make_vault(VAULT)


@pytest.fixture
async def client(vault):
    async with Client(create_server(vault, claude_homes=[])) as connected:
        yield connected


async def test_only_write_tools_are_marked_as_writing(client):
    """Clients may auto-approve read-only tools, so every tool that writes must say so."""
    tools = (await client.list_tools()).tools
    writers = {t.name for t in tools if not t.annotations.read_only_hint}
    assert writers == {"create_note", "update_note", "apply_fix", "rename_note", "save_schema"}
    assert {t.name for t in tools} - writers == {
        "vault_overview",
        "search_notes",
        "list_notes",
        "read_note",
        "lint_vault",
        "list_fixes",
        "infer_schema",
        "list_memories",
        "read_memory",
        "list_sessions",
        "read_session",
        "list_new_sources",
    }


async def test_created_note_is_readable_at_once(client):
    """An agent reads back what it just wrote, with the same version."""
    created = await client.call_tool(
        "create_note",
        {
            "folder": "ideas",
            "title": "Event Bus",
            "body": "Like [[queue]].",
            "summary": "s",
            "frontmatter": {"title": "Event Bus", "type": "idea", "status": "seed"},
        },
    )
    note = (await client.call_tool("read_note", {"path": "ideas/event-bus"})).structured_content
    assert note["version"] == created.structured_content["version"]
    queue = (await client.call_tool("read_note", {"path": "ideas/queue"})).structured_content
    assert "ideas/event-bus.md" in queue["backlinks"]


async def test_refused_create_explains_the_fix(client):
    """Agents fix their call from the error message, so it must name the problem."""
    result = await client.call_tool(
        "create_note",
        {"folder": "ideas", "title": "X", "body": "", "summary": "s", "frontmatter": {"type": "y"}},
    )
    assert result.is_error
    assert "expected 'idea'" in result.content[0].text


async def test_search_then_read_with_backlinks(client):
    """The core agent loop: find a note, open it, follow who links to it."""
    hits = (await client.call_tool("search_notes", {"query": "kafka"})).structured_content
    assert [h["path"] for h in hits["result"]] == ["ideas/queue.md"]
    note = (await client.call_tool("read_note", {"path": "ideas/queue"})).structured_content
    assert note["title"] == "Queue"
    assert note["frontmatter"]["status"] == "seed"
    assert note["backlinks"] == ["ideas/cache-layer.md"]
    assert len(note["version"]) == 64


async def test_read_note_returns_the_on_disk_spelling(client):
    """Paths in answers must match real files, whatever casing the agent used."""
    note = (await client.call_tool("read_note", {"path": "IDEAS/Queue"})).structured_content
    assert note["path"] == "ideas/queue.md"


async def test_read_note_resolves_outgoing_links(client):
    """Agents follow links without guessing paths."""
    note = (
        await client.call_tool("read_note", {"path": "ideas/cache-layer.md"})
    ).structured_content
    assert note["links"] == [{"target": "queue", "resolved": "ideas/queue.md"}]


@pytest.mark.parametrize(
    "path",
    [
        "../outside.md",
        "/etc/passwd",
        ".gideon/schema.yaml",
        "ideas/../../outside",
        "private/diary",
        "Private/diary.md",
        "ideas\\..\\private\\diary",
        "nope",
    ],
)
async def test_read_note_refuses_paths_outside_the_vault(client, vault, path):
    """Agents must not read outside the vault, Gideon's config, or folders the user ignored."""
    (vault.parent / "outside.md").write_text("secret")
    result = await client.call_tool("read_note", {"path": path})
    assert result.is_error
    assert "secret" not in str(result.content)


async def test_new_notes_are_found_without_restart(client, vault):
    """Users keep writing in Obsidian while the server runs."""
    (vault / "ideas/fresh-note.md").write_text(NOTE.format(title="Fresh", body="zeppelin"))
    hits = (await client.call_tool("search_notes", {"query": "zeppelin"})).structured_content
    assert [h["path"] for h in hits["result"]] == ["ideas/fresh-note.md"]


async def test_overview_and_lint(client):
    """The overview maps the vault; lint reports schema problems with counts."""
    overview = (await client.call_tool("vault_overview", {})).structured_content
    assert overview["notes"] == 3
    assert overview["folders"] == {"ideas": 2, "loose": 1}
    assert "ideas" in overview["schema"]
    report = (await client.call_tool("lint_vault", {})).structured_content
    assert report["by_rule"]["unknown-folder"] == 1
    assert report["findings"][0]["severity"] == "error"


async def test_lint_without_schema_explains_next_step(make_vault, tmp_path, monkeypatch):
    """Without a schema the agent must learn how the user can create one."""
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    async with Client(create_server(make_vault({"a.md": "x"}))) as client:
        result = await client.call_tool("lint_vault", {})
    assert result.is_error
    assert "gideon schema infer" in result.content[0].text


async def test_serve_over_stdio(vault, tmp_path):
    """`gideon serve` must speak clean MCP on stdout, as real clients launch it."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "gideon", "serve", "--vault", str(vault)],
        env={"GIDEON_CACHE_DIR": str(tmp_path / "stdio-cache")},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        result = await session.call_tool("search_notes", {"query": "redis"})
    assert [h["path"] for h in result.structured_content["result"]] == ["ideas/cache-layer.md"]


async def test_update_after_a_user_edit_reports_a_conflict(client, vault):
    """The agent's stale copy must lose to the user's newer edit, and learn the new version."""
    note = (await client.call_tool("read_note", {"path": "ideas/queue"})).structured_content
    (vault / "ideas/queue.md").write_text(NOTE.format(title="Queue", body="User edit."))
    result = await client.call_tool(
        "update_note",
        {"path": "ideas/queue", "base_version": note["version"], "body": "Agent.", "summary": "s"},
    )
    assert result.is_error
    assert "changed since you read it" in result.content[0].text
    assert "User edit." in (vault / "ideas/queue.md").read_text()
    fresh = (await client.call_tool("read_note", {"path": "ideas/queue"})).structured_content
    updated = await client.call_tool(
        "update_note",
        {
            "path": "ideas/queue",
            "base_version": fresh["version"],
            "append": "- done",
            "summary": "Mark done.",
            "section": "Log",
        },
    )
    assert updated.structured_content["path"] == "ideas/queue.md"
    overview = (await client.call_tool("vault_overview", {})).structured_content
    assert overview["recent_writes"][-1].endswith("update | ideas/queue.md: Mark done.")


async def test_file_this_prompt_walks_through_the_write_tools(client):
    """Clients offer the prompt as a command; it must lead to the real tools and ask on doubt."""
    prompts = (await client.list_prompts()).prompts
    assert [p.name for p in prompts] == ["file_this", "adapt_vault", "ingest_sessions"]
    result = await client.get_prompt("file_this", {"subject": "Use SQS for the queue."})
    text = result.messages[0].content.text
    for step in ("vault_overview", "search_notes", "update_note", "create_note", "ask me"):
        assert step in text
    assert text.endswith("What to file:\nUse SQS for the queue.")


async def test_list_and_apply_fix(client, vault):
    """An agent can show a fix's diff, then apply exactly that fix."""
    path = vault / "ideas/queue.md"
    path.write_text(path.read_text().replace("type: idea\n", ""))
    listed = (await client.call_tool("list_fixes", {})).structured_content
    fix = next(f for f in listed["fixes"] if f["rule"] == "missing-type")
    assert fix["path"] == "ideas/queue.md" and "+type: idea" in fix["diff"]
    args = {k: fix[k] for k in ("path", "rule", "version")}
    assert not (await client.call_tool("apply_fix", args)).is_error
    assert "type: idea" in path.read_text()
    assert (await client.call_tool("apply_fix", args)).is_error


async def test_rename_note_updates_links(client, vault):
    args = {"path": "ideas/queue", "new_path": "ideas/job-queue", "summary": "Clearer name."}
    assert (await client.call_tool("rename_note", args)).structured_content == {
        "path": "ideas/job-queue.md",
        "version": (
            await client.call_tool("read_note", {"path": "ideas/job-queue"})
        ).structured_content["version"],
    }
    assert "[[job-queue]]" in (vault / "ideas/cache-layer.md").read_text()


MESSY = {
    "ideas/cache.md": "---\ntype: idea\ntags: [infra]\n---\nSee [[queue]].\n",
    "ideas/queue.md": "---\ntype: idea\ntags: [Infra]\n---\nThe queue that\nwe use for\njobs and\n"
    "emails.\n",
    "ideas/workers.md": "---\ntags: [infra]\n---\nWorkers read the [[queue]].\n",
}


async def test_adapt_vault_prompt_leads_a_messy_vault_to_no_errors(
    make_vault, tmp_path, monkeypatch
):
    """Following the prompt's steps with the real tools must leave lint without errors."""
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(server, "SYNC_INTERVAL_SECONDS", 0)
    vault = make_vault(MESSY)
    async with Client(create_server(vault)) as client:
        prompt = (await client.get_prompt("adapt_vault")).messages[0].content.text
        tools = {t.name for t in (await client.list_tools()).tools}
        steps = re.findall(r"\b([a-z]+_[a-z_]+)\b", prompt)
        assert {"infer_schema", "save_schema", "list_fixes", "apply_fix"} <= set(steps)
        assert {s for s in steps if s not in ("tag_aliases",)} <= tools
        assert "write nothing until I approve" in prompt

        inferred = (await client.call_tool("infer_schema", {})).content[0].text
        assert not (vault / ".gideon").exists()
        args = {"schema": inferred, "summary": "Approved by the user."}
        assert not (await client.call_tool("save_schema", args)).is_error
        assert (await client.call_tool("save_schema", args)).is_error
        fixes = (await client.call_tool("list_fixes", {})).structured_content["fixes"]
        assert {f["rule"] for f in fixes} == {"tag-spelling", "missing-type", "hard-wrap"}
        for fix in fixes:
            read = (await client.call_tool("read_note", {"path": fix["path"]})).structured_content
            args = {"path": fix["path"], "rule": fix["rule"], "version": read["version"]}
            assert not (await client.call_tool("apply_fix", args)).is_error
        report = (await client.call_tool("lint_vault", {})).structured_content
        assert report["errors"] == 0
        assert "similar-tags" not in report["by_rule"] and "hard-wrap" not in report["by_rule"]
