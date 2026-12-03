"""Atomic JSON configuration storage."""
import json
import os
import tempfile
from pathlib import Path

from .paths import SYSTEM_CONFIG_FILE, preferences_path
from .users import UserContext
from .validation import empty_preferences, empty_system_config, validate_preferences, validate_system_config


class ConfigStore:
    def __init__(self, system_file: Path = SYSTEM_CONFIG_FILE):
        self.system_file = Path(system_file)

    def load_system(self) -> tuple[dict, bool]:
        if not self.system_file.exists():
            return empty_system_config(), False
        from .validation import load_json
        return validate_system_config(load_json(self.system_file)), True

    def load_preferences(self, context: UserContext) -> tuple[dict, bool]:
        path = preferences_path(context.home)
        if not path.exists():
            return empty_preferences(), False
        from .validation import load_json
        return validate_preferences(load_json(path)), True

    @staticmethod
    def _atomic_write(path: Path, value: dict, mode: int, owner: tuple[int, int] | None = None) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temp_path = Path(temporary)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_path, mode)
            if owner is not None and os.geteuid() == 0:
                os.chown(temp_path, owner[0], owner[1])
            os.replace(temp_path, path)
            dir_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def save_system(self, value: dict) -> None:
        validate_system_config(value)
        self._atomic_write(self.system_file, value, 0o644)

    def save_preferences(self, value: dict, context: UserContext) -> None:
        validate_preferences(value)
        path = preferences_path(context.home)
        config_home = path.parents[2]
        for directory, chown_existing in (
            (config_home, False),
            (path.parents[1], True),
            (path.parent, True),
        ):
            existed = directory.exists()
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.geteuid() == 0 and (chown_existing or not existed):
                os.chown(directory, context.uid, context.gid)
        self._atomic_write(path, value, 0o600, (context.uid, context.gid))
