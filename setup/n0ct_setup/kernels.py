"""Read-only Arch kernel inventory and safe kernel-selection planning.

Package installation/removal remains the responsibility of N0ctOS patch files
executed by n0ct-patch. This module only inspects the current system and
resolves the user's requested selection policy.
"""
from pathlib import Path
import platform
import subprocess

from .catalog import CONFIG


KERNEL_PROFILES = (
    {
        "id": "linux",
        "package": "linux",
        "headers_package": "linux-headers",
    },
    {
        "id": "linux-lts",
        "package": "linux-lts",
        "headers_package": "linux-lts-headers",
    },
    {
        "id": "linux-zen",
        "package": "linux-zen",
        "headers_package": "linux-zen-headers",
    },
    {
        "id": "linux-hardened",
        "package": "linux-hardened",
        "headers_package": "linux-hardened-headers",
    },
)
KERNEL_IDS = frozenset(profile["id"] for profile in KERNEL_PROFILES)
DEFAULT_KERNEL = CONFIG["domains"]["kernels"]["default"][0]


def _run_query(runner, command: list[str]) -> tuple[bool, list[str]]:
    try:
        result = runner(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False, []

    if result.returncode != 0:
        return False, []

    return True, [
        line.strip()
        for line in (result.stdout or "").splitlines()
        if line.strip()
    ]


def detect_kernels(
    module_root: Path = Path("/usr/lib/modules"),
    release: str | None = None,
    runner=subprocess.run,
) -> dict:
    """Return installed kernel packages and the running kernel without side effects."""
    module_root = Path(module_root)
    running_release = release or platform.release()

    try:
        module_releases = sorted(
            path.name for path in module_root.iterdir() if path.is_dir()
        )
    except OSError:
        module_releases = []

    package_db_available, package_rows = _run_query(runner, ["pacman", "-Qq"])
    installed_packages = set(package_rows) if package_db_available else set()

    module_package_owners = {}
    if package_db_available:
        for module_release in module_releases:
            module_dir = module_root / module_release
            owner_query_ok, owner_rows = _run_query(
                runner,
                ["pacman", "-Qqo", str(module_dir)],
            )
            if owner_query_ok and owner_rows:
                module_package_owners[module_release] = owner_rows[0]

    running_module_dir = module_root / running_release
    running_package_owner = module_package_owners.get(running_release)
    known_kernel_packages = {profile["package"] for profile in KERNEL_PROFILES}
    additional_installed_kernels = sorted(
        set(module_package_owners.values()) - known_kernel_packages
    )

    profiles = []
    for profile in KERNEL_PROFILES:
        package = profile["package"]
        profiles.append({
            **profile,
            "installed": package in installed_packages,
            "headers_installed": profile["headers_package"] in installed_packages,
            "running": package == running_package_owner,
        })

    return {
        "schema_version": 1,
        "architecture": platform.machine() or "unknown",
        "running_release": running_release,
        "running_package": running_package_owner,
        "running_module_directory_present": running_module_dir.is_dir(),
        "module_releases": module_releases,
        "package_database_available": package_db_available,
        "additional_installed_kernels": additional_installed_kernels,
        "profiles": profiles,
        "default_for_fresh_install": DEFAULT_KERNEL,
        "selection_policy": {
            "fresh_install_default": DEFAULT_KERNEL,
            "preserve_installed_on_modify": True,
            "remove_only_when_explicitly_requested": True,
            "minimum_selected_kernels": 1,
        },
        "side_effects": False,
    }


def resolve_kernel_selection(
    installed: list[str] | None = None,
    add: list[str] | None = None,
    remove: list[str] | None = None,
    *,
    mode: str,
    running_package: str | None = None,
) -> dict:
    """Resolve kernel IDs without installing, removing, or dispatching packages.

    Installed identifiers not recognized by this version are preserved. Only
    known profiles may be added or explicitly removed. A fresh install with no
    explicit kernel selection defaults to linux-zen; Modify never silently
    replaces the running system's existing selection.
    """
    if mode not in {"fresh", "modify"}:
        raise ValueError("kernel selection mode must be 'fresh' or 'modify'")

    installed = list(installed or [])
    add = list(add or [])
    remove = list(remove or [])

    for name, values in (("installed", installed), ("add", add), ("remove", remove)):
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError(f"kernel {name} selections must contain non-empty IDs")
        if len(values) != len(set(values)):
            raise ValueError(f"kernel {name} selections must not contain duplicates")

    unknown_requests = (set(add) | set(remove)) - KERNEL_IDS
    if unknown_requests:
        raise ValueError(
            "unsupported kernel profile(s): " + ", ".join(sorted(unknown_requests))
        )

    overlap = set(add) & set(remove)
    if overlap:
        raise ValueError(
            "a kernel profile cannot be added and removed in the same operation: "
            + ", ".join(sorted(overlap))
        )

    default_applied = False
    effective_add = [item for item in add if item not in installed]
    effective_remove = [item for item in remove if item in installed]

    if mode == "fresh" and not installed and not add and not remove:
        effective_add = [DEFAULT_KERNEL]
        default_applied = True

    final = [item for item in installed if item not in effective_remove]
    for item in effective_add:
        if item not in final:
            final.append(item)

    if not final:
        raise ValueError("at least one kernel must remain selected")

    warnings = []
    if running_package and running_package in effective_remove:
        warnings.append(
            f"{running_package} is currently running; removing its package does not "
            "unload the running kernel, but can remove files needed before reboot. "
            "Verify the replacement kernel and boot entry before applying."
        )

    return {
        "mode": mode,
        "installed": installed,
        "add": effective_add,
        "remove": effective_remove,
        "final": final,
        "default_applied": default_applied,
        "warnings": warnings,
        "side_effects": False,
    }
