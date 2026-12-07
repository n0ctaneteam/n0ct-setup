"""Persistent system locale and timezone settings."""
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .paths import SYSTEM_CONFIG_FILE
from .store import ConfigStore
from .users import require_administrator_caller


LOCALE_KEYS = {
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LC_NUMERIC",
    "LC_TIME",
    "LC_COLLATE",
    "LC_MONETARY",
    "LC_MESSAGES",
    "LC_PAPER",
    "LC_NAME",
    "LC_ADDRESS",
    "LC_TELEPHONE",
    "LC_MEASUREMENT",
    "LC_IDENTIFICATION",
}
_LOCALE_VALUE = re.compile(
    r"^(?:C|POSIX|[A-Za-z]{2,3}_[A-Za-z]{2,3})(?:\.[A-Za-z0-9_-]+)?(?:@[A-Za-z0-9_-]+)?$"
)
_TIMEZONE_VALUE = re.compile(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+.-]+)+$")
_UTF8_CHARMAP = re.compile(r"^utf[-_]?8$", re.IGNORECASE)


def _locale_gen_key(locale_name: str, charmap: str) -> str:
    """Return the exported locale spelling for a locale.gen name/charmap pair."""
    locale_name = locale_name.strip()
    if not _UTF8_CHARMAP.fullmatch(charmap.strip()):
        return locale_name

    modifier = locale_name.find("@")
    base = locale_name if modifier < 0 else locale_name[:modifier]
    suffix = "" if modifier < 0 else locale_name[modifier:]
    if re.search(r"\\.(?:utf8|utf-8)$", base, re.IGNORECASE):
        base = re.sub(r"\\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
    elif not re.search(r"\\.[A-Za-z0-9_-]+$", base):
        base += ".UTF-8"
    return base + suffix


def normalize_locale_settings(value: dict) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("locale settings must be a JSON object")
    unknown = set(value) - LOCALE_KEYS
    if unknown:
        raise ValueError("unsupported locale key(s): " + ", ".join(sorted(unknown)))
    normalized = {}
    for key, locale in value.items():
        if not isinstance(key, str) or not isinstance(locale, str):
            raise ValueError("locale keys and values must be strings")
        locale = locale.strip()
        if locale not in {"C", "POSIX"}:
            modifier = locale.find("@")
            base = locale if modifier < 0 else locale[:modifier]
            suffix = "" if modifier < 0 else locale[modifier:]
            if not re.search(r"\.[A-Za-z0-9_-]+$", base):
                base += ".UTF-8"
            elif re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
                base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
            locale = base + suffix
        if not _LOCALE_VALUE.fullmatch(locale):
            raise ValueError(f"invalid locale value for {key}: {locale!r}")
        # LC_ALL is accepted only so older system.json files can be read.
        # systemd locale.conf does not support it; persist specific categories.
        if key != "LC_ALL":
            normalized[key] = locale
    lang = normalized.get("LANG")
    if not lang:
        raise ValueError("locale settings must include LANG")
    normalized.setdefault("LC_CTYPE", lang)
    return normalized


def normalize_timezone(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("timezone must be a string")
    timezone = value.strip()
    if not _TIMEZONE_VALUE.fullmatch(timezone) or ".." in timezone.split("/"):
        raise ValueError(f"invalid IANA timezone identifier: {value!r}")
    return timezone


def read_locale_settings(store: ConfigStore | None = None) -> tuple[dict, str] | None:
    store = store or ConfigStore()
    system, exists = store.load_system()
    if not exists:
        return None
    settings = system.get("settings", {})
    locale = settings.get("locale")
    timezone = settings.get("timezone")
    if not isinstance(locale, dict) or not isinstance(timezone, str):
        return None
    return normalize_locale_settings(locale), normalize_timezone(timezone)


def save_locale_settings(
    locale: dict,
    timezone: str,
    store: ConfigStore | None = None,
    target_root: Path = Path("/"),
) -> dict:
    """Persist the applied locale/timezone while preserving all other settings."""
    locale = normalize_locale_settings(locale)
    timezone = normalize_timezone(timezone)
    target_root = Path(target_root)
    system_file = (
        SYSTEM_CONFIG_FILE
        if target_root == Path("/")
        else target_root / SYSTEM_CONFIG_FILE.relative_to("/")
    )
    store = store or ConfigStore(system_file=system_file)
    system, _ = store.load_system()
    settings = system.setdefault("settings", {})
    settings["locale"] = locale
    settings["timezone"] = timezone
    store.save_system(system)
    return {"saved": True, "locale": locale, "timezone": timezone, "path": str(system_file)}


def _atomic_write_text(path: Path, value: str, mode: int = 0o644) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_path, mode)
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _locale_gen_lines(locale: dict, root: Path) -> list[str]:
    # Environment aliases use e.g. en_IN.UTF-8, while Arch's locale.gen and
    # SUPPORTED files may correctly name the same locale as "en_IN UTF-8".
    wanted = {
        value for value in locale.values()
        if value not in {"", "C", "POSIX"}
    }
    wanted.add("en_US.UTF-8")
    locale_gen = root / "etc/locale.gen"
    supported = root / "usr/share/i18n/SUPPORTED"

    source = []
    try:
        source = locale_gen.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        pass

    supported_lines = {}
    try:
        for raw in supported.read_text(encoding="utf-8", errors="replace").splitlines():
            fields = raw.split()
            if len(fields) >= 2:
                key = _locale_gen_key(fields[0], fields[1])
                if key in wanted:
                    supported_lines[key] = f"{fields[0]} {fields[1]}"
    except FileNotFoundError:
        pass

    enabled = set()
    output = []
    for line in source:
        stripped = line.lstrip()
        commented = stripped.startswith("#")
        candidate = stripped[1:].strip() if commented else stripped
        fields = candidate.split()
        if len(fields) >= 2:
            key = _locale_gen_key(fields[0], fields[1])
        else:
            key = ""

        if key in wanted:
            # Preserve the target's canonical locale.gen spelling (for example
            # "en_IN UTF-8"), but enable a matching commented entry.
            output.append(f"{fields[0]} {fields[1]}" if commented else line)
            enabled.add(key)
        else:
            output.append(line)

    for locale_name in sorted(wanted - enabled):
        entry = supported_lines.get(locale_name)
        if entry:
            output.append(entry)
            enabled.add(locale_name)

    missing = sorted(wanted - enabled)
    if "en_US.UTF-8" in missing:
        raise RuntimeError(
            "the target does not provide en_US UTF-8 in /usr/share/i18n/SUPPORTED or /etc/locale.gen"
        )
    if missing:
        raise RuntimeError("unsupported UTF-8 locale(s): " + ", ".join(missing))
    return output

def apply_locale_settings(
    locale: dict,
    timezone: str,
    store: ConfigStore | None = None,
    runner=subprocess.run,
    root: Path = Path("/"),
    dry_run: bool = False,
) -> dict:
    """Generate and activate locale/timezone settings on the running system."""
    require_administrator_caller()
    locale = normalize_locale_settings(locale)
    timezone = normalize_timezone(timezone)
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("system root must be an absolute path")

    locale_gen_path = root / "etc/locale.gen"
    generated_lines = _locale_gen_lines(locale, root)
    locale_conf_path = root / "etc/locale.conf"
    locale_conf = "".join(f"{key}={value}\n" for key, value in sorted(locale.items()))

    if dry_run:
        return {
            "applied": False,
            "dry_run": True,
            "locale_gen": str(locale_gen_path),
            "locale_conf": str(locale_conf_path),
            "locale": locale,
            "timezone": timezone,
        }

    _atomic_write_text(locale_gen_path, "\n".join(generated_lines) + "\n")
    result = runner(
        ["locale-gen"],
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(detail or f"locale-gen failed with exit status {result.returncode}")

    _atomic_write_text(locale_conf_path, locale_conf)
    default_locale = root / "etc/default/locale"
    if default_locale.parent.is_dir():
        _atomic_write_text(default_locale, locale_conf)

    if root == Path("/"):
        result = runner(
            ["timedatectl", "set-timezone", timezone],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(detail or f"timedatectl failed with exit status {result.returncode}")
    else:
        zoneinfo = root / "usr/share/zoneinfo" / timezone
        if not zoneinfo.is_file():
            raise RuntimeError(f"timezone database entry does not exist: {timezone}")
        localtime = root / "etc/localtime"
        localtime.unlink(missing_ok=True)
        localtime.symlink_to(Path("/usr/share/zoneinfo") / timezone)
        _atomic_write_text(root / "etc/timezone", timezone + "\n")

    save_locale_settings(locale, timezone, store=store, target_root=root)
    return {
        "applied": True,
        "locale": locale,
        "timezone": timezone,
    }
