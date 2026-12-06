"""Read-only detection of installed N0ctOS environment components."""
import subprocess

from .catalog import CONFIG
from .store import ConfigStore
from .users import require_administrator_caller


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



def reconcile_installed_environment_components(
    store: ConfigStore | None = None,
    catalog: dict = CONFIG,
    runner=subprocess.run,
) -> dict:
    """Persist newly detected environment packages as installed ownership.

    This reconciliation is additive: it records packages already present on the
    machine, but never deletes stored ownership merely because detection is
    temporarily incomplete or a package was removed outside this application.
    """
    require_administrator_caller()
    store = store or ConfigStore()
    system, _ = store.load_system()
    inventory = detect_installed_environment_components(catalog=catalog, runner=runner)
    if not inventory.get("available"):
        return {
            "available": False,
            "components": [],
            "added": [],
            "updated": False,
            "package_count": inventory.get("package_count", 0),
        }

    installed = system.setdefault("installed", {})
    current = set(installed.get("environments", []))
    detected = set(inventory.get("components", []))
    added = sorted(detected - current)
    if added:
        installed["environments"] = sorted(current | detected)
        store.save_system(system)

    return {
        "available": True,
        "components": sorted(detected),
        "added": added,
        "updated": bool(added),
        "package_count": inventory.get("package_count", 0),
    }
