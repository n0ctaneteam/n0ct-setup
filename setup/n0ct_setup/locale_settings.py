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
    if re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
        base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
    elif not re.search(r"\.[A-Za-z0-9_-]+$", base):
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
            if re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
                base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
            elif not re.search(r"\.[A-Za-z0-9_-]+$", base):
                base += ".UTF-8"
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

def _read_locale_conf(path: Path) -> dict[str, str]:
    values = {}
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _normalize_locale_alias(value: str) -> str:
    value = value.strip()
    modifier = value.find("@")
    base = value if modifier < 0 else value[:modifier]
    suffix = "" if modifier < 0 else value[modifier:]
    if re.search(r"\.(?:utf8|utf-8)$", base, re.IGNORECASE):
        base = re.sub(r"\.(?:utf8|utf-8)$", ".UTF-8", base, flags=re.IGNORECASE)
    return base + suffix


def _active_locale_gen_aliases(path: Path) -> set[str]:
    aliases = set()
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return aliases
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if len(fields) >= 2:
            aliases.add(_locale_gen_key(fields[0], fields[1]))
    return aliases


def _timezone_matches(root: Path, timezone: str, runner) -> bool:
    systemd_timezone_matches = None
    if root == Path("/"):
        try:
            result = runner(
                ["timedatectl", "show", "--property=Timezone", "--value"],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if result.returncode == 0:
                systemd_timezone_matches = (result.stdout or "").strip() == timezone
        except (OSError, subprocess.SubprocessError):
            pass

    timezone_file = root / "etc/timezone"
    try:
        timezone_file_matches = (
            timezone_file.read_text(encoding="utf-8", errors="replace").strip() == timezone
        )
    except FileNotFoundError:
        timezone_file_matches = False

    localtime = root / "etc/localtime"
    zoneinfo = root / "usr/share/zoneinfo" / timezone
    try:
        target = os.readlink(localtime)
        if not os.path.isabs(target):
            target = os.path.normpath(os.path.join(str(localtime.parent), target))
        localtime_matches = target.rstrip("/").endswith("/usr/share/zoneinfo/" + timezone)
    except OSError:
        try:
            localtime_matches = (
                localtime.is_file()
                and zoneinfo.is_file()
                and localtime.read_bytes() == zoneinfo.read_bytes()
            )
        except OSError:
            localtime_matches = False

    if systemd_timezone_matches is not None:
        return systemd_timezone_matches and localtime_matches
    return timezone_file_matches and localtime_matches


def _locale_state_mismatches(locale: dict, timezone: str, root: Path, runner) -> list[str]:
    mismatches = []
    expected = {key: value for key, value in locale.items() if key != "LC_ALL"}

    locale_files = [(root / "etc/locale.conf", "/etc/locale.conf")]
    default_locale = root / "etc/default/locale"
    if default_locale.is_file():
        locale_files.append((default_locale, "/etc/default/locale"))

    for path, label in locale_files:
        actual_conf = _read_locale_conf(path)
        for key, value in expected.items():
            if actual_conf.get(key) != value:
                mismatches.append(f"{label}: {key} differs")
        actual_locale_keys = {
            key for key in actual_conf
            if key == "LANG" or key.startswith("LC_")
        }
        for key in sorted(actual_locale_keys - set(expected)):
            mismatches.append(f"{label}: unexpected {key} is present")

    wanted = {
        value for value in expected.values()
        if value not in {"", "C", "POSIX"}
    }
    wanted.add("en_US.UTF-8")
    active_gen = _active_locale_gen_aliases(root / "etc/locale.gen")
    missing_gen = sorted(wanted - active_gen)
    if missing_gen:
        mismatches.append("/etc/locale.gen: missing enabled " + ", ".join(missing_gen))

    try:
        result = runner(
            ["locale", "-a"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode != 0:
            mismatches.append("locale -a could not be read")
        else:
            available = {
                _normalize_locale_alias(line)
                for line in (result.stdout or "").splitlines()
                if line.strip()
            }
            missing_generated = sorted(wanted - available)
            if missing_generated:
                mismatches.append("generated locales missing " + ", ".join(missing_generated))
    except (OSError, subprocess.SubprocessError):
        mismatches.append("locale -a could not be executed")

    if not _timezone_matches(root, timezone, runner):
        mismatches.append(f"system timezone differs from {timezone}")

    return mismatches


def reconcile_locale_settings(
    store: ConfigStore | None = None,
    runner=subprocess.run,
    root: Path = Path("/"),
    dry_run: bool = False,
) -> dict:
    """Verify deployed locale/timezone state against the authoritative system.json."""
    require_administrator_caller()
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("system root must be an absolute path")

    store = store or ConfigStore()
    saved = read_locale_settings(store=store)
    if saved is None:
        return {
            "synchronized": False,
            "repaired": False,
            "reason": "system.json does not contain locale and timezone settings",
        }

    locale, timezone = saved
    if not dry_run:
        # Migrate old system.json values (bare locale names / legacy LC_ALL),
        # but avoid rewriting the authoritative file on every healthy startup.
        system, _exists = store.load_system()
        settings = system.get("settings", {})
        raw_locale = settings.get("locale", {})
        raw_timezone = settings.get("timezone")
        if raw_locale != locale or raw_timezone != timezone:
            save_locale_settings(locale, timezone, store=store, target_root=root)
    mismatches = _locale_state_mismatches(locale, timezone, root, runner)
    if not mismatches:
        return {
            "synchronized": True,
            "repaired": False,
            "locale": locale,
            "timezone": timezone,
        }

    result = apply_locale_settings(
        locale,
        timezone,
        store=store,
        runner=runner,
        root=root,
        dry_run=dry_run,
    )
    result["synchronized"] = False if dry_run else True
    result["repaired"] = not dry_run
    result["mismatches"] = mismatches
    return result


def apply_locale_settings(
    locale: dict,
    timezone: str,
    store: ConfigStore | None = None,
    runner=subprocess.run,
    root: Path = Path("/"),
    dry_run: bool = False,
) -> dict:
    """Persist desired settings first, then generate and deploy the OS locale."""
    require_administrator_caller()
    locale = normalize_locale_settings(locale)
    timezone = normalize_timezone(timezone)
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("system root must be an absolute path")

    locale_gen_path = root / "etc/locale.gen"
    locale_conf_path = root / "etc/locale.conf"
    locale_conf = "".join(f"{key}={value}\n" for key, value in sorted(locale.items()))

    if dry_run:
        _locale_gen_lines(locale, root)
        return {
            "applied": False,
            "dry_run": True,
            "locale_gen": str(locale_gen_path),
            "locale_conf": str(locale_conf_path),
            "locale": locale,
            "timezone": timezone,
        }

    # system.json is the source of truth. Commit the requested state before
    # validating/generating locale entries or changing any deployed files.
    saved = save_locale_settings(locale, timezone, store=store, target_root=root)

    generated_lines = _locale_gen_lines(locale, root)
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
        raise RuntimeError(
            "system.json was saved, but locale-gen failed; the next locale reconciliation will retry. "
            + (detail or f"locale-gen exited with status {result.returncode}")
        )

    if root == Path("/"):
        result = runner(
            ["locale", "-a"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "system.json was saved and locale-gen completed, but generated locales could not be verified."
            )
        available = {
            _normalize_locale_alias(line)
            for line in (result.stdout or "").splitlines()
            if line.strip()
        }
        wanted = {
            value for value in locale.values()
            if value not in {"", "C", "POSIX"}
        }
        wanted.add("en_US.UTF-8")
        missing = sorted(wanted - available)
        if missing:
            raise RuntimeError(
                "system.json was saved, but locale-gen did not produce: "
                + ", ".join(missing)
            )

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
            raise RuntimeError(
                "system.json and locale files were saved, but timezone activation failed; "
                "the next locale reconciliation will retry. "
                + (detail or f"timedatectl exited with status {result.returncode}")
            )
    else:
        zoneinfo = root / "usr/share/zoneinfo" / timezone
        if not zoneinfo.is_file():
            raise RuntimeError(
                f"system.json and locale files were saved, but timezone database entry does not exist: {timezone}"
            )
        localtime = root / "etc/localtime"
        localtime.unlink(missing_ok=True)
        localtime.symlink_to(Path("/usr/share/zoneinfo") / timezone)
        _atomic_write_text(root / "etc/timezone", timezone + "\n")

    return {
        "applied": True,
        "saved": saved,
        "locale": locale,
        "timezone": timezone,
    }
