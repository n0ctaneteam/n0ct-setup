"""Safe XDG default-application application."""
from pathlib import Path
import os
import configparser
import shutil
import stat
import subprocess
import tempfile

from .store import ConfigStore
from .users import resolve_user_context


DEFAULT_MIME_TYPES = (
    "x-scheme-handler/http",
    "x-scheme-handler/https",
    "text/html",
    "x-scheme-handler/mailto",
    "inode/directory",
    "text/plain",
    "text/markdown",
    "application/json",
    "application/xml",
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "image/svg+xml",
    "image/avif",
    "video/mp4",
    "video/webm",
    "video/x-matroska",
    "audio/mpeg",
    "audio/ogg",
    "audio/flac",
    "audio/wav",
    "application/zip",
    "application/x-tar",
    "application/gzip",
    "application/x-xz",
    "application/x-7z-compressed",
    "application/vnd.rar",
)


def detect_xdg_defaults(
    home: Path,
    environ: dict | None = None,
    *,
    user_only: bool = False,
) -> dict[str, str | None]:
    """Read explicit MIME defaults, optionally limiting the scan to user overrides.

    System-wide defaults are deliberately excluded during preference
    reconciliation: a missing user override means "Use system default", not
    that the system's current handler should be pinned as a user preference.
    """
    env = environ or os.environ
    config_home = Path(env.get("XDG_CONFIG_HOME") or (Path(home) / ".config"))
    data_home = Path(env.get("XDG_DATA_HOME") or (Path(home) / ".local/share"))
    candidates = [
        config_home / "mimeapps.list",
        data_home / "applications" / "mimeapps.list",
    ]
    if not user_only:
        candidates.extend((
            Path("/etc/xdg/mimeapps.list"),
            Path("/usr/local/share/applications/mimeapps.list"),
            Path("/usr/share/applications/mimeapps.list"),
        ))

    effective: dict[str, str | None] = {mime: None for mime in DEFAULT_MIME_TYPES}
    found: set[str] = set()
    for path in candidates:
        if not path.is_file():
            continue
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        try:
            parser.read(path, encoding="utf-8")
        except (OSError, configparser.Error):
            continue
        if not parser.has_section("Default Applications"):
            continue
        section = parser["Default Applications"]
        for mime in DEFAULT_MIME_TYPES:
            if mime in found or mime not in section:
                continue
            handlers = [value.strip() for value in section.get(mime, "").split(";") if value.strip()]
            if not handlers:
                found.add(mime)
                continue
            handler = handlers[0]
            if not desktop_entry_exists(handler, Path(home)):
                # Ignore dangling handlers and allow a lower-priority XDG file
                # to provide a valid association instead.
                continue
            effective[mime] = handler
            found.add(mime)
    return effective


def reconcile_xdg_defaults(
    target_uid: int | None = None,
    store: ConfigStore | None = None,
) -> dict:
    """Synchronize the selected user's saved defaults with their live XDG state."""
    context = resolve_user_context(target_uid)
    store = store or ConfigStore()
    preferences, _ = store.load_preferences(context)
    current = dict(preferences.get("xdg_defaults", {}))
    actual = detect_xdg_defaults(
        context.home,
        user_only=True,
        environ={
            **os.environ,
            "HOME": str(context.home),
            "XDG_CONFIG_HOME": str(context.home / ".config"),
            "XDG_DATA_HOME": str(context.home / ".local/share"),
        },
    )
    updated = False
    for mime, handler in actual.items():
        # An absent user override is already "Use system default". Only
        # convert a previously saved handler to an explicit clear when that
        # saved handler has disappeared from mimeapps.list.
        if handler is None and mime not in current:
            continue
        if current.get(mime) != handler or mime not in current:
            current[mime] = handler
            updated = True

    if updated:
        # Replace only managed MIME groups; preserve unrelated preferences.
        preferences["xdg_defaults"] = current
        store.save_preferences(preferences, context)
    return {
        "available": True,
        "updated": updated,
        "defaults": actual,
    }


def desktop_entry_exists(desktop_file: str, home: Path) -> bool:
    search_paths = (
        Path(home) / ".local/share/applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    )
    return any((directory / desktop_file).is_file() for directory in search_paths)


def _user_mimeapps_files(home: Path, environ: dict | None) -> tuple[Path, Path]:
    env = environ or os.environ
    config_home = Path(env.get("XDG_CONFIG_HOME") or (Path(home) / ".config"))
    data_home = Path(env.get("XDG_DATA_HOME") or (Path(home) / ".local/share"))
    return (
        config_home / "mimeapps.list",
        data_home / "applications" / "mimeapps.list",
    )


def _remove_user_default(
    path: Path,
    mime_type: str,
    dry_run: bool,
    uid: int | None,
    gid: int | None,
) -> bool:
    """Remove one Default Applications key without rewriting other MIME data."""
    try:
        original = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False

    lines = original.splitlines(keepends=True)
    in_defaults = False
    removed = False
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_defaults = stripped == "[Default Applications]"
            output.append(line)
            continue

        if in_defaults and not stripped.startswith(("#", ";")) and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key == mime_type:
                removed = True
                continue
        output.append(line)

    if not removed:
        return False
    if dry_run:
        return True

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    existing_mode = stat.S_IMODE(path.stat().st_mode)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.writelines(output)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary_name, existing_mode)
        if uid is not None and gid is not None and os.geteuid() == 0:
            os.chown(temporary_name, uid, gid)
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise
    return True


def _fix_user_ownership(
    paths: tuple[Path, ...],
    uid: int | None,
    gid: int | None,
    home: Path,
) -> None:
    if uid is None or gid is None or os.geteuid() != 0:
        return

    home = Path(home)
    candidates: set[Path] = set()
    for path in paths:
        candidate = Path(path)
        while candidate == home or home in candidate.parents:
            candidates.add(candidate)
            if candidate == home:
                break
            candidate = candidate.parent

    # xdg-mime may create ~/.config or ~/.local/share/applications while
    # running elevated. Fix directory ownership as well as the MIME files so
    # the desktop user can edit those paths after the setup application exits.
    for path in sorted(candidates, key=lambda item: len(item.parts), reverse=True):
        try:
            if path.exists() and not path.is_symlink():
                os.chown(path, uid, gid)
        except OSError as exc:
            raise RuntimeError(f"could not set ownership on {path}: {exc}") from exc


def apply_xdg_defaults(
    defaults: dict,
    home: Path,
    runner=subprocess.run,
    environ: dict | None = None,
    dry_run: bool = False,
    uid: int | None = None,
    gid: int | None = None,
) -> list[str]:
    """Apply MIME mappings immediately for one account without using a shell.

    A null desktop entry means "Use system default": remove only this user's
    explicit Default Applications override so normal XDG precedence can apply.
    """
    if not defaults:
        return []

    env = dict(os.environ if environ is None else environ)
    env["HOME"] = str(Path(home))
    env.setdefault("XDG_CONFIG_HOME", str(Path(home) / ".config"))
    env.setdefault("XDG_DATA_HOME", str(Path(home) / ".local/share"))

    needs_xdg_mime = any(desktop_file is not None for desktop_file in defaults.values())
    executable = shutil.which("xdg-mime", path=env.get("PATH")) if needs_xdg_mime else None
    if needs_xdg_mime and not executable:
        raise RuntimeError("xdg-mime is not installed; cannot apply XDG defaults")

    user_files = _user_mimeapps_files(home, env)
    results = []
    for mime_type, desktop_file in sorted(defaults.items()):
        if desktop_file is None:
            removed = False
            for path in user_files:
                removed = _remove_user_default(path, mime_type, dry_run, uid, gid) or removed
            results.append(
                f"{'would clear' if dry_run else 'cleared'} {mime_type}"
                + (" (user override removed)" if removed else " (no user override)")
            )
            continue

        if not desktop_entry_exists(desktop_file, home):
            raise RuntimeError(
                f"cannot set {mime_type}: desktop entry {desktop_file} is not installed"
            )
        command = [str(executable), "default", desktop_file, mime_type]
        if dry_run:
            results.append("would set " + mime_type + " -> " + desktop_file)
            continue
        completed = runner(command, check=False, text=True, capture_output=True, env=env)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(f"xdg-mime failed for {mime_type}: {detail or completed.returncode}")
        results.append(f"set {mime_type} -> {desktop_file}")

    _fix_user_ownership(user_files, uid, gid, Path(home))
    return results
