"""Dispatcher for the existing n0ct-patch executable."""
from pathlib import Path
import shutil
import subprocess

from .paths import DEFAULT_PATCHES_DIR


def dispatch_explicit_batch(
    patch_names: list[str],
    patches_dir: Path = DEFAULT_PATCHES_DIR,
    executable: str = "n0ct-patch",
    dry_run: bool = False,
    runner=subprocess.run,
) -> list[str]:
    """Run selected patch files in order through n0ct-patch's explicit batch."""
    if not patch_names:
        return []

    root = Path(patches_dir).resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"patch directory is not a directory: {root}")

    resolved = []
    for name in patch_names:
        candidate = Path(name)
        path = candidate.resolve(strict=True) if candidate.is_absolute() else (root / candidate).resolve(strict=True)
        if not path.is_file() or not path.is_relative_to(root):
            raise ValueError(f"patch reference escapes the patch directory or is not a file: {name}")
        resolved.append(str(path))

    command_executable = shutil.which(executable)
    if command_executable is None and Path(executable).is_file():
        command_executable = str(Path(executable).resolve())
    if command_executable is None:
        raise FileNotFoundError(f"{executable} was not found in PATH")

    command = [command_executable, "-p", str(root), *resolved, "--auto", "--color", "never"]
    if dry_run:
        command.append("--dry-run")

    completed = runner(command, check=False, text=True)
    if completed.returncode != 0:
        raise subprocess.CalledProcessError(completed.returncode, command)
    return command
