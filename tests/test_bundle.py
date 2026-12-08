import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_bundle_version_matches_package():
    manifest = json.loads((ROOT / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert manifest["version"] == project["version"]
    assert (ROOT / manifest["server"]["entry_point"]).is_file()
