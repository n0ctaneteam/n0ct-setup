"""Read-only detection of installed N0ctOS environment components."""
import subprocess

from .catalog import CONFIG


def detect_installed_environment_components(catalog: dict = CONFIG, runner=subprocess.run) -> dict:
    """Match environment components against packages in pacman's local database.

    Package state is separate from system.json ownership. Packages installed
    manually are still reported as installed in the setup UI.
    """
    options = catalog.get("domains", {}).get("environments", {}).get("options", {})
    try:
        result = runner(
            ["pacman", "-Qq"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return {"available": False, "components": [], "package_count": 0}

    if result.returncode != 0:
        return {"available": False, "components": [], "package_count": 0}

    installed_packages = {
        line.strip() for line in (result.stdout or "").splitlines() if line.strip()
    }
    matches = []
    shared_matches = {}

    for identifier, option in options.items():
        packages = option.get("packages", [])
        if not packages or not set(packages).issubset(installed_packages):
            continue
        shared_id = option.get("shared_id")
        if shared_id:
            existing = shared_matches.get(shared_id)
            is_core = option.get("profile") == "development.core"
            if existing is None or is_core:
                shared_matches[shared_id] = (identifier, is_core)
        else:
            matches.append(identifier)

    matches.extend(identifier for identifier, _ in shared_matches.values())
    return {
        "available": True,
        "components": sorted(set(matches)),
        "package_count": len(installed_packages),
    }
