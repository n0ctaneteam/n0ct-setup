"""Canonical N0ctOS setup paths."""
from pathlib import Path

SYSTEM_DATA_DIR = Path("/usr/share/N0ctOS/local/data")
SYSTEM_CONFIG_FILE = SYSTEM_DATA_DIR / "system.json"
USER_CONFIG_RELATIVE = Path(".config/N0ctOS/data/preferences.json")
DEFAULT_PATCHES_DIR = Path("/usr/share/N0ctOS/patches")
SCHEMA_DIR = Path("/usr/share/n0ctos-setup/schemas")


def preferences_path(home: Path) -> Path:
    return Path(home) / USER_CONFIG_RELATIVE
