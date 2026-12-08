"""Add Gideon to the MCP config of the AI clients installed on this machine."""

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Change:
    """One client config that gains or updates its `gideon` server entry.

    Attributes:
        client: The client's display name.
        path: The JSON config file.
        key: The config key that holds the servers.
        config: The whole config as it will be written.
    """

    client: str
    path: Path
    key: str
    config: dict


class SetupError(Exception):
    """A client config exists but cannot be read as JSON, so it is left alone."""


def client_configs(
    home: Path | None = None, platform: str | None = None, appdata: Path | None = None
) -> dict[str, tuple[Path, str]]:
    """Locate each supported client's user-level MCP config.

    Args:
        home: The user's home folder; defaults to `Path.home()`.
        platform: A `sys.platform` value; defaults to the current one.
        appdata: Windows' roaming app data folder; defaults to `$APPDATA`.

    Returns:
        Client name to (config file, key that holds the servers).
    """
    home = home or Path.home()
    platform = platform or sys.platform
    if platform == "win32":
        apps = appdata or Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    elif platform == "darwin":
        apps = home / "Library" / "Application Support"
    else:
        apps = home / ".config"
    return {
        "Claude Code": (home / ".claude.json", "mcpServers"),
        "Claude Desktop": (apps / "Claude" / "claude_desktop_config.json", "mcpServers"),
        "Cursor": (home / ".cursor" / "mcp.json", "mcpServers"),
        "VS Code": (apps / "Code" / "User" / "mcp.json", "servers"),
    }


def plan_setup(vault: Path, configs: dict[str, tuple[Path, str]]) -> list[Change]:
    """Work out which installed clients need a `gideon` entry for this vault.

    A client counts as installed when its config file or that file's folder exists.

    Args:
        vault: The vault folder.
        configs: The clients to consider, as returned by `client_configs`.

    Returns:
        The configs to write; clients already set up for this vault are left out.

    Raises:
        SetupError: A config file is not a JSON object (VS Code allows comments, for one).
    """
    args = ["gideon-kb", "serve", "--vault", str(vault.resolve())]
    changes = []
    for client, (path, key) in configs.items():
        if not path.parent.is_dir():
            continue
        try:
            config = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, ValueError) as exc:
            raise SetupError(f"{client}: cannot read {path} as JSON ({exc}); left alone") from exc
        if not isinstance(config, dict) or not isinstance(config.get(key, {}), dict):
            raise SetupError(f"{client}: unexpected layout in {path}; left alone")
        entry = {"command": "uvx", "args": args}
        if key == "servers":
            entry = {"type": "stdio", **entry}
        if config.get(key, {}).get("gideon") == entry:
            continue
        changes.append(
            Change(client, path, key, {**config, key: {**config.get(key, {}), "gideon": entry}})
        )
    return changes


def apply_setup(changes: list[Change]) -> None:
    """Write each changed config, replacing the file in one step.

    The new file keeps the old one's permissions (configs can hold tokens), or 0600 when new,
    and a symlinked config is updated at its target.

    Args:
        changes: The changes from `plan_setup`.
    """
    for change in changes:
        path = change.path.resolve()
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                os.chmod(tmp, mode)
                f.write(json.dumps(change.config, ensure_ascii=False, indent=2) + "\n")
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
