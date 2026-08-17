"""Agent configuration.

Reads ~/.config/photoworld/config.json (file mode should be 0600). The file
holds the bearer token, server URL, and watched-folder path. In dev, all three
can be overridden by environment variables so we can smoke-test without
touching the on-disk config.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "photoworld"
CONFIG_PATH = CONFIG_DIR / "config.json"


@dataclass
class Config:
    server_url: str
    token: str
    watch_folder: Path


def _from_env() -> Config | None:
    url = os.environ.get("PHOTOWORLD_SERVER_URL")
    token = os.environ.get("PHOTOWORLD_TOKEN")
    folder = os.environ.get("PHOTOWORLD_WATCH_FOLDER")
    if url and token and folder:
        return Config(server_url=url.rstrip("/"), token=token, watch_folder=Path(folder).expanduser())
    return None


def load() -> Config:
    env = _from_env()
    if env is not None:
        return env
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"config not found at {CONFIG_PATH}; either create it or set "
            "PHOTOWORLD_SERVER_URL / PHOTOWORLD_TOKEN / PHOTOWORLD_WATCH_FOLDER"
        )
    data = json.loads(CONFIG_PATH.read_text())
    return Config(
        server_url=data["server_url"].rstrip("/"),
        token=data["token"],
        watch_folder=Path(data["watch_folder"]).expanduser(),
    )


def save(cfg: Config) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps({
        "server_url": cfg.server_url,
        "token": cfg.token,
        "watch_folder": str(cfg.watch_folder),
    }, indent=2))
    os.chmod(CONFIG_PATH, stat.S_IRUSR | stat.S_IWUSR)  # 0600
