"""Strict validators for setup state and configuration templates."""
import json
import re
from pathlib import Path
from typing import Any

from .catalog import CONFIG
from .resolver import resolve_selections

SCHEMA_VERSION = 1
SYSTEM_DOMAINS = tuple(
    name for name, definition in CONFIG["domains"].items()
    if definition["scope"] == "system"
)
IDENTITY_KEYS = {
    "user", "users", "uid", "user_id", "gid", "username", "user_name",
    "home", "home_dir", "homepath", "homedir", "target_user", "target_uid",
    "account", "accounts", "accountname", "owner",
    "fullname", "realname", "displayname", "login", "loginname",
    "email", "useremail", "gecos", "shell", "user_shell", "login_shell",
    "groups", "primary_group", "password", "passwd", "password_hash",
    "credential", "credentials", "personal_details", "user_details",
    "created_by", "modified_by",
}
HOME_PATH_RE = re.compile(
    r"^(?:/home/[^/]+(?:/|$)|/root(?:/|$)|/run/user/[0-9]+(?:/|$)|~(?:[^/]+)?(?:/|$))"
)
MIME_RE = re.compile(r"^[A-Za-z0-9.+_-]+/[A-Za-z0-9.+_-]+$")
SCHEME_RE = re.compile(r"^x-scheme-handler/[A-Za-z0-9.+_-]+$")
DESKTOP_RE = re.compile(r"^[A-Za-z0-9_.+-]+\.desktop$")


def _reject_identity_fields(value: Any, location: str = "$") -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().casefold().replace("-", "_")
            if normalized in IDENTITY_KEYS:
                raise ValueError(f"{location}: account identity field {key!r} is not allowed in configuration")
            _reject_identity_fields(nested, f"{location}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            _reject_identity_fields(nested, f"{location}[{index}]")
    elif isinstance(value, str) and HOME_PATH_RE.match(value.strip()):
        raise ValueError(f"{location}: account-specific home/runtime paths are not allowed in configuration")




LOCALE_KEYS = {
    "LANG", "LC_ALL", "LC_CTYPE", "LC_NUMERIC", "LC_TIME", "LC_COLLATE",
    "LC_MONETARY", "LC_MESSAGES", "LC_PAPER", "LC_NAME", "LC_ADDRESS",
    "LC_TELEPHONE", "LC_MEASUREMENT", "LC_IDENTIFICATION",
}
LOCALE_VALUE_RE = re.compile(
    r"^(?:C|POSIX|[A-Za-z]{2,3}_[A-Za-z]{2,3})(?:\.[A-Za-z0-9_-]+)?(?:@[A-Za-z0-9_-]+)?$"
)
TIMEZONE_VALUE_RE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+.-]+)+$")


def _validate_locale_settings(value: Any, name: str) -> dict:
    locale = _require_object(value, name)
    _check_keys(locale, LOCALE_KEYS, name)
    if "LANG" not in locale:
        raise ValueError(f"{name} must include LANG")
    for key, item in locale.items():
        if not isinstance(item, str) or not LOCALE_VALUE_RE.fullmatch(item):
            raise ValueError(f"{name}.{key} is not a valid locale identifier: {item!r}")
    if "LC_CTYPE" in locale and not locale["LC_CTYPE"]:
        raise ValueError(f"{name}.LC_CTYPE must not be empty")
    return locale


def _validate_timezone(value: Any, name: str) -> str:
    if not isinstance(value, str) or not TIMEZONE_VALUE_RE.fullmatch(value):
        raise ValueError(f"{name} must be a valid IANA timezone identifier")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError(f"{name} contains an invalid timezone path")
    return value


def _validate_locale_and_timezone(settings: dict, name: str) -> None:
    has_locale = "locale" in settings
    has_timezone = "timezone" in settings
    if has_locale != has_timezone:
        raise ValueError(f"{name}.locale and {name}.timezone must be stored together")
    if has_locale:
        _validate_locale_settings(settings["locale"], f"{name}.locale")
        _validate_timezone(settings["timezone"], f"{name}.timezone")


def _validate_driver_settings(value: Any, name: str) -> dict:
    drivers = _require_object(value, name)
    from .drivers import _profile_map

    allowed_profiles = set(_profile_map())
    for card_id, profile_id in drivers.items():
        if not isinstance(card_id, str) or not (
            card_id == "cpu" or re.fullmatch(r"gpu-[A-Fa-f0-9:._-]+", card_id)
        ):
            raise ValueError(f"{name} contains an unsupported hardware card ID: {card_id!r}")
        if not isinstance(profile_id, str) or (
            profile_id not in allowed_profiles and profile_id != "disabled"
        ):
            raise ValueError(f"{name}.{card_id} contains an unsupported driver profile: {profile_id!r}")
    return drivers


def _validate_sessions_settings(value: Any, name: str) -> dict:
    sessions = _require_object(value, name)
    _check_keys(sessions, {"default_greeter"}, name)
    if "default_greeter" in sessions:
        greeter = sessions["default_greeter"]
        allowed = set(CONFIG["domains"].get("greeters", {}).get("options", {}))
        if greeter not in ("", None, *allowed):
            raise ValueError(f"{name}.default_greeter must be one of {sorted(allowed)} or empty")
    return sessions


def _require_object(value: Any, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


def _check_keys(value: dict, allowed: set[str], name: str) -> None:
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"{name} contains unsupported field(s): {', '.join(sorted(unknown))}")


def _check_string_list(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ValueError(f"{name} must be an array of non-empty strings")
    if len(value) != len(set(value)):
        raise ValueError(f"{name} must not contain duplicate entries")
    return value



def _validate_xdg_defaults(value: Any, name: str, allow_null: bool) -> dict:
    defaults = _require_object(value, name)
    for mime_type, desktop_file in defaults.items():
        if not isinstance(mime_type, str) or not (
            MIME_RE.fullmatch(mime_type) or SCHEME_RE.fullmatch(mime_type)
        ):
            raise ValueError(f"invalid XDG MIME type or handler: {mime_type!r}")
        if desktop_file is None and allow_null:
            continue
        if not isinstance(desktop_file, str) or not DESKTOP_RE.fullmatch(desktop_file):
            raise ValueError(f"invalid XDG desktop entry for {mime_type!r}: {desktop_file!r}")
    return defaults


def empty_system_config() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "core": {
            "audio": "pipewire",
            "bluetooth": "bluez",
            "network": {"manager": "NetworkManager", "wifi_fallback": "iwd"},
        },
        "installed": {domain: [] for domain in SYSTEM_DOMAINS},
        "settings": {},
    }


def empty_preferences() -> dict:
    return {"schema_version": SCHEMA_VERSION, "xdg_defaults": {}, "keybindings": {}}


def validate_system_config(value: Any) -> dict:
    value = _require_object(value, "system.json")
    _reject_identity_fields(value)
    _check_keys(value, {"schema_version", "core", "installed", "settings"}, "system.json")
    if value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported system.json schema_version: {value.get('schema_version')!r}")
    if value.get("core") != empty_system_config()["core"]:
        raise ValueError("system.json core components must match the fixed N0ctOS audio, Bluetooth and network stack")
    installed = _require_object(value.get("installed"), "system.json.installed")
    _check_keys(installed, set(SYSTEM_DOMAINS), "system.json.installed")
    for domain in SYSTEM_DOMAINS:
        installed.setdefault(domain, [])
        _check_string_list(installed[domain], f"system.json.installed.{domain}")
    settings = _require_object(value.get("settings", {}), "system.json.settings")
    _validate_locale_and_timezone(settings, "system.json.settings")
    if "sessions" in settings:
        _validate_sessions_settings(settings["sessions"], "system.json.settings.sessions")
    if "drivers" in settings:
        _validate_driver_settings(settings["drivers"], "system.json.settings.drivers")
    if "zram" in settings:
        from .zram import normalize_zram_settings

        saved_zram_settings = settings["zram"]
        if isinstance(saved_zram_settings, dict) and "_apply_now" in saved_zram_settings:
            raise ValueError("system.json.settings.zram must not contain transient _apply_now")
        try:
            normalize_zram_settings(settings["zram"])
        except ValueError as error:
            raise ValueError(f"system.json.settings.zram: {error}") from error
    _validate_xdg_defaults(
        settings.get("xdg_defaults", {}),
        "system.json.settings.xdg_defaults",
        allow_null=False,
    )
    return value


def validate_preferences(value: Any) -> dict:
    value = _require_object(value, "preferences.json")
    _reject_identity_fields(value)
    _check_keys(value, {"schema_version", "xdg_defaults", "keybindings"}, "preferences.json")
    if value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported preferences.json schema_version: {value.get('schema_version')!r}")
    _validate_xdg_defaults(
        value.get("xdg_defaults", {}),
        "preferences.json.xdg_defaults",
        allow_null=True,
    )
    _require_object(value.get("keybindings", {}), "preferences.json.keybindings")
    return value


def validate_template(value: Any, catalog: dict = CONFIG) -> dict:
    value = _require_object(value, "template")
    _reject_identity_fields(value)
    _check_keys(value, {"schema_version", "system", "preferences"}, "template")
    if value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"unsupported template schema_version: {value.get('schema_version')!r}")
    system = _require_object(value.get("system", {}), "template.system")
    _check_keys(system, {"add", "remove", "settings"}, "template.system")
    system_domains = {
        name for name, definition in catalog.get("domains", {}).items()
        if definition.get("scope") == "system"
    }
    selections_by_action = {}
    for action in ("add", "remove"):
        selections = _require_object(system.get(action, {}), f"template.system.{action}")
        _check_keys(selections, system_domains, f"template.system.{action}")
        for domain, identifiers in selections.items():
            _check_string_list(identifiers, f"template.system.{action}.{domain}")
            options = catalog["domains"][domain].get("options", {})
            unknown = set(identifiers) - set(options)
            if unknown:
                raise ValueError(
                    f"unknown {domain} option(s): {', '.join(sorted(unknown))}; "
                    "the domain catalog has not registered these identifiers"
                )
        selections_by_action[action] = selections
    system_settings = _require_object(system.get("settings", {}), "template.system.settings")
    _validate_locale_and_timezone(system_settings, "template.system.settings")
    if "sessions" in system_settings:
        _validate_sessions_settings(system_settings["sessions"], "template.system.settings.sessions")
    if "drivers" in system_settings:
        _validate_driver_settings(system_settings["drivers"], "template.system.settings.drivers")
    if "zram" in system_settings:
        from .zram import normalize_zram_settings

        zram_settings = _require_object(system_settings["zram"], "template.system.settings.zram")
        zram_apply_now = zram_settings.get("_apply_now", False)
        if not isinstance(zram_apply_now, bool):
            raise ValueError("template.system.settings.zram._apply_now must be a boolean")
        try:
            normalize_zram_settings(zram_settings)
        except ValueError as error:
            raise ValueError(f"template.system.settings.zram: {error}") from error
    # Resolve the requested set once without installed-state context. This
    # catches dependency cycles, conflicts between newly selected options,
    # and invalid single-selection domains during template validation.
    resolve_selections(
        selections_by_action["add"],
        selections_by_action["remove"],
        installed={},
        catalog=catalog,
    )
    preferences = _require_object(value.get("preferences", {}), "template.preferences")
    _check_keys(preferences, {"xdg_defaults", "keybindings"}, "template.preferences")
    validate_preferences({"schema_version": SCHEMA_VERSION, **preferences})
    return value


def load_json(path: Path) -> dict:
    def unique_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = item
        return result
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    _reject_identity_fields(value)
    return _require_object(value, str(path))
