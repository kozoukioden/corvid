"""User settings and secrets.

Settings live in a JSON file in the per-user config dir; API keys live in the
OS keychain (Windows Credential Manager) via `keyring`, never in plain files.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

import keyring
from platformdirs import user_config_dir, user_data_dir

APP = "corvid"
# On Windows the installer puts the app in %LOCALAPPDATA%\CORVID, which is the same folder as
# %LOCALAPPDATA%\corvid (case-insensitive), so user data goes under the app identifier instead.
DIR_NAME = "io.github.kozoukioden.corvid" if os.name == "nt" else APP
CONFIG_DIR = Path(os.environ.get("CORVID_CONFIG_DIR") or user_config_dir(DIR_NAME, appauthor=False))
DATA_DIR = Path(os.environ.get("CORVID_DATA_DIR") or user_data_dir(DIR_NAME, appauthor=False))
SETTINGS_FILE = CONFIG_DIR / "settings.json"

LEGACY_ITEMS = ("settings.json", "corvid.db", "corvid.db-wal", "corvid.db-shm",
                "archive", "cache", "models", "reports", "uploads")


def migrate_legacy(old: Path, new: Path) -> list[str]:
    """Move data written by 0.1.x (%LOCALAPPDATA%\\corvid) into the new folder, once."""
    if old == new or not old.is_dir() or (new / "corvid.db").exists() or (new / "settings.json").exists():
        return []
    moved = []
    for name in LEGACY_ITEMS:
        src = old / name
        if src.exists() and not (new / name).exists():
            new.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(src), str(new / name))
                moved.append(name)
            except OSError:
                pass
    return moved


if os.name == "nt" and not os.environ.get("CORVID_DATA_DIR") and not os.environ.get("CORVID_CONFIG_DIR"):
    migrate_legacy(Path(user_data_dir(APP, appauthor=False)), DATA_DIR)

# Keys a user may store. Values go to the OS keychain.
SECRET_NAMES = (
    "gemini", "groq", "openrouter", "cerebras", "mistral",
    "hibp", "leakcheck", "intelx", "brave", "google", "google_cx", "mapillary", "ipinfo", "shodan", "saucenao",
)


@dataclass
class Settings:
    concurrency: int = 48          # global in-flight requests
    per_host: int = 2              # in-flight requests per registered domain
    timeout: float = 12.0
    proxy: str | None = None       # e.g. socks5h://127.0.0.1:9050 for Tor
    doh: str = "https://cloudflare-dns.com/dns-query"  # "" = system resolver
    language: str = "en"
    theme: str = "dossier"
    nsfw: bool = False
    ai_order: list[str] = field(default_factory=lambda: ["gemini", "groq", "cerebras", "openrouter", "mistral", "ollama"])
    ollama_url: str = "http://127.0.0.1:11434"
    models: dict[str, str] = field(default_factory=dict)  # provider -> model override
    vision_models: dict[str, str] = field(default_factory=dict)  # provider -> vision model override
    sites_url: str = "https://raw.githubusercontent.com/kozoukioden/corvid/main/core/corvid/data/sites.json"
    monitor_enabled: bool = True
    temp_upload: bool = False      # allow sending local images to a 1-hour temp host for reverse search

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def public(self) -> dict:
        d = asdict(self)
        d["secrets"] = {name: has_secret(name) for name in SECRET_NAMES}
        return d


def get_secret(name: str) -> str | None:
    env = os.environ.get(f"CORVID_{name.upper()}_KEY")
    if env:
        return env
    try:
        return keyring.get_password(APP, name)
    except Exception:  # keyring backend missing
        return None


def set_secret(name: str, value: str | None) -> None:
    if name not in SECRET_NAMES:
        raise ValueError(f"unknown secret {name!r}")
    if value:
        keyring.set_password(APP, name, value)
    else:
        try:
            keyring.delete_password(APP, name)
        except Exception:
            pass


def has_secret(name: str) -> bool:
    return bool(get_secret(name))
