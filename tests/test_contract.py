"""Fail on any change to what 1.x promises: tool names, arguments, outputs, and the schema.

Descriptions are left out, so tool docs can improve freely. When a change is additive
(a new tool, a new optional argument, a new output field), regenerate the snapshot with
`GIDEON_UPDATE_CONTRACT=1 uv run pytest tests/test_contract.py` and commit it. Anything
else breaks the compatibility promise in docs/compatibility.md and must wait for 2.0.
"""

import json
import os
from pathlib import Path

import pytest
from mcp import Client

from gideon.schema import Schema
from gideon.server import create_server

pytestmark = pytest.mark.anyio
SNAPSHOT = Path(__file__).with_name("contract.json")


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _strip(value):
    """Drop descriptions and titles, which are documentation, not contract."""
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in ("description", "title")}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


async def _contract(vault: Path) -> dict:
    async with Client(create_server(vault, claude_homes=[])) as client:
        tools = (await client.list_tools()).tools
        prompts = (await client.list_prompts()).prompts
    return {
        "tools": {
            t.name: {
                "input": _strip(t.input_schema),
                "output": _strip(t.output_schema),
                "annotations": t.annotations.model_dump(exclude_none=True, by_alias=True),
            }
            for t in sorted(tools, key=lambda t: t.name)
        },
        "prompts": {
            p.name: sorted((a.name, bool(a.required)) for a in p.arguments or [])
            for p in sorted(prompts, key=lambda p: p.name)
        },
        "schema": _strip(Schema.model_json_schema()),
    }


async def test_contract_is_unchanged(make_vault, tmp_path, monkeypatch):
    monkeypatch.setenv("GIDEON_CACHE_DIR", str(tmp_path / "cache"))
    # JSON round trip turns tuples into lists, as in the stored snapshot.
    current = json.loads(json.dumps(await _contract(make_vault({}))))
    if os.environ.get("GIDEON_UPDATE_CONTRACT"):
        SNAPSHOT.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    assert current == json.loads(SNAPSHOT.read_text()), (
        "the 1.x contract changed; see the docstring of tests/test_contract.py"
    )
