from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def make_vault(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    """Build a vault in tmp_path from a {relative path: content} mapping."""

    def build(files: dict[str, str]) -> Path:
        root = tmp_path / "vault"
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
        root.mkdir(exist_ok=True)
        return root

    return build
