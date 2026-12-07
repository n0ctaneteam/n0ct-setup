"""Safe XDG default-application application."""
from pathlib import Path
import os
import shutil
import stat
import subprocess
import tempfile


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
) -> None:
    if uid is None or gid is None or os.geteuid() != 0:
        return
    for path in paths:
        try:
            if path.is_file() and not path.is_symlink():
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
        _fix_user_ownership(user_files, uid, gid)
        results.append(f"set {mime_type} -> {desktop_file}")
    return results
