"""Safe XDG default-application application."""
from pathlib import Path
import shutil
import subprocess


def desktop_entry_exists(desktop_file: str, home: Path) -> bool:
    search_paths = (
        Path(home) / ".local/share/applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    )
    return any((directory / desktop_file).is_file() for directory in search_paths)


def apply_xdg_defaults(
    defaults: dict,
    home: Path,
    runner=subprocess.run,
    environ: dict | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Apply MIME-to-desktop mappings for the current user; never use a shell."""
    if not defaults:
        return []

    executable = shutil.which("xdg-mime")
    if not executable:
        raise RuntimeError("xdg-mime is not installed; cannot apply XDG defaults")

    results = []
    for mime_type, desktop_file in sorted(defaults.items()):
        if desktop_file is None:
            continue
        if not desktop_entry_exists(desktop_file, home):
            results.append(f"skipped {mime_type}: {desktop_file} is not installed")
            continue
        command = [executable, "default", desktop_file, mime_type]
        if dry_run:
            results.append("would set " + mime_type + " -> " + desktop_file)
            continue
        completed = runner(command, check=False, text=True, capture_output=True, env=environ)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(f"xdg-mime failed for {mime_type}: {detail or completed.returncode}")
        results.append(f"set {mime_type} -> {desktop_file}")
    return results
