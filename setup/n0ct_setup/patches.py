"""Dispatcher for the existing n0ct-patch executable."""
from pathlib import Path

import yaml
import shutil
import subprocess

from .paths import DEFAULT_PATCHES_DIR



def packages_from_add_patches(
    patch_names: list[str],
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> list[str]:
    """Read package targets from authoritative N0ctOS add-patch YAML files.

    Catalogue entries contain presentation metadata and patch references only.
    Package membership is derived exclusively from each patch's packages.add
    operation. Non-package patches (downloads, files, commands) return no
    package targets and remain valid selectable components.
    """
    if not patch_names:
        return []

    root = Path(patches_dir).resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"patch directory is not a directory: {root}")

    packages = []
    for name in patch_names:
        candidate = Path(name)
        path = candidate.resolve(strict=True) if candidate.is_absolute() else (root / candidate).resolve(strict=True)
        if not path.is_file() or not path.is_relative_to(root):
            raise ValueError(f"patch reference escapes the patch directory or is not a file: {name}")

        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as error:
            raise ValueError(f"could not read package operations from patch {name}: {error}") from error

        if not isinstance(document, dict):
            raise ValueError(f"patch {name} must contain a YAML mapping")

        operations = document.get("packages", {})
        if operations is None:
            continue
        if not isinstance(operations, dict):
            raise ValueError(f"patch {name} has an invalid packages section")

        additions = operations.get("add", [])
        if not isinstance(additions, list) or any(
            not isinstance(package, str) or not package.strip()
            for package in additions
        ):
            raise ValueError(f"patch {name} has invalid packages.add entries")
        packages.extend(package.strip() for package in additions)

    return sorted(set(packages))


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
