import json
import sys
from pathlib import Path

import pytest

from gideon.cli import main
from gideon.setup import SetupError, apply_setup, client_configs, plan_setup


@pytest.fixture
def clients(tmp_path):
    home = tmp_path / "home"
    configs = client_configs(home, "linux")
    for path, _ in configs.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    return configs


def test_setup_adds_gideon_and_keeps_other_servers(tmp_path, clients):
    vault = tmp_path / "vault"
    vault.mkdir()
    cursor, _ = clients["Cursor"]
    cursor.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}))

    apply_setup(plan_setup(vault, clients))

    data = json.loads(cursor.read_text())
    assert data["keep"] == 1
    assert data["mcpServers"]["other"] == {"command": "x"}
    assert data["mcpServers"]["gideon"]["args"] == ["gideon-kb", "serve", "--vault", str(vault)]
    vscode = json.loads(clients["VS Code"][0].read_text())
    assert vscode["servers"]["gideon"]["type"] == "stdio"
    assert {c for c, (p, _) in clients.items() if p.exists()} == set(clients)


def test_setup_twice_changes_nothing(tmp_path, clients):
    apply_setup(plan_setup(tmp_path, clients))
    assert plan_setup(tmp_path, clients) == []


def test_setup_skips_clients_not_installed(tmp_path):
    configs = client_configs(tmp_path / "empty-home", "linux")
    assert plan_setup(tmp_path, configs) == []


def test_setup_leaves_unreadable_config_alone(tmp_path, clients):
    cursor, _ = clients["Cursor"]
    cursor.write_text("{ // a comment\n}")
    with pytest.raises(SetupError, match="Cursor"):
        plan_setup(tmp_path, clients)
    assert cursor.read_text() == "{ // a comment\n}"


def test_client_paths_per_platform(tmp_path):
    home = Path("/h")
    assert client_configs(home, "darwin")["Claude Desktop"][0] == (
        home / "Library/Application Support/Claude/claude_desktop_config.json"
    )
    win = client_configs(home, "win32", tmp_path)
    assert win["VS Code"][0] == tmp_path / "Code/User/mcp.json"


def test_setup_command_asks_before_writing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    (tmp_path / ".cursor").mkdir()
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["setup", "--vault", str(tmp_path)]) == 1
    assert not (tmp_path / ".cursor" / "mcp.json").exists()

    assert main(["setup", "--vault", str(tmp_path), "--yes"]) == 0
    assert main(["setup", "--vault", str(tmp_path), "--yes"]) == 0
    assert "nothing to change" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_setup_keeps_config_permissions(tmp_path, clients):
    code, _ = clients["Claude Code"]
    code.write_text("{}")
    code.chmod(0o600)
    apply_setup(plan_setup(tmp_path, clients))
    assert code.stat().st_mode & 0o777 == 0o600
    assert clients["Cursor"][0].stat().st_mode & 0o777 == 0o600
