"""Read-only detection of installed N0ctOS environment components."""
import subprocess
from pathlib import Path

from .catalog import CONFIG
from .patches import packages_from_add_patches
from .paths import DEFAULT_PATCHES_DIR
from .store import ConfigStore
from .users import require_administrator_caller


def _inventory_patch_root(patches_dir: Path) -> Path:
    """Use the installed N0ctOS patch tree, or the source tree in development."""
    root = Path(patches_dir)
    if root.is_dir():
        return root
    source_root = Path(__file__).resolve().parent.parent / "patches"
    return source_root if source_root.is_dir() else root

def detect_installed_environment_components(
    catalog: dict = CONFIG,
    runner=subprocess.run,
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Match environment components against packages in pacman's local database.

    Package state is separate from system.json ownership. Packages installed
    manually are still reported as installed in the setup UI.
    """
    patches_dir = _inventory_patch_root(patches_dir)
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
        packages = packages_from_add_patches(
            option.get("patches", {}).get("add", []),
            patches_dir=patches_dir,
        )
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
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Synchronize saved environment ownership with a successful package query.

    An unavailable inventory is a no-op. Once pacman's local database has been
    read successfully, its detected component set replaces stale saved state.
    """
    require_administrator_caller()
    store = store or ConfigStore()
    system, _ = store.load_system()
    inventory = detect_installed_environment_components(catalog=catalog, runner=runner, patches_dir=patches_dir)
    if not inventory.get("available"):
        return {
            "available": False,
            "components": [],
            "added": [],
            "removed": [],
            "updated": False,
            "package_count": inventory.get("package_count", 0),
        }

    installed = system.setdefault("installed", {})
    current = set(installed.get("environments", []))
    detected = set(inventory.get("components", []))
    added = sorted(detected - current)
    removed = sorted(current - detected)

    # A successful local-package query is authoritative. Replace the saved
    # ownership list so packages removed outside N0ctOS do not stay selected.
    if current != detected:
        installed["environments"] = sorted(detected)
        store.save_system(system)

    return {
        "available": True,
        "components": sorted(detected),
        "added": added,
        "removed": removed,
        "updated": bool(added or removed),
        "package_count": inventory.get("package_count", 0),
    }



def detect_installed_application_components(
    catalog: dict = CONFIG,
    runner=subprocess.run,
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Detect browser/application package components from pacman's local DB."""
    patches_dir = _inventory_patch_root(patches_dir)
    options = catalog.get("domains", {}).get("applications", {}).get("options", {})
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
    components = []
    for identifier, option in options.items():
        packages = packages_from_add_patches(
            option.get("patches", {}).get("add", []),
            patches_dir=patches_dir,
        )
        if packages and set(packages).issubset(installed_packages):
            components.append(identifier)

    return {
        "available": True,
        "components": sorted(components),
        "package_count": len(installed_packages),
    }


def reconcile_installed_application_components(
    store: ConfigStore | None = None,
    catalog: dict = CONFIG,
    runner=subprocess.run,
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Persist the exact detected application ownership after a successful query."""
    require_administrator_caller()
    store = store or ConfigStore()
    system, _ = store.load_system()
    inventory = detect_installed_application_components(
        catalog=catalog, runner=runner, patches_dir=patches_dir
    )
    if not inventory.get("available"):
        return {
            "available": False,
            "components": [],
            "added": [],
            "removed": [],
            "updated": False,
            "package_count": inventory.get("package_count", 0),
        }

    installed = system.setdefault("installed", {})
    current = set(installed.get("applications", []))
    detected = set(inventory.get("components", []))
    added = sorted(detected - current)
    removed = sorted(current - detected)
    if current != detected:
        installed["applications"] = sorted(detected)
        store.save_system(system)

    return {
        "available": True,
        "components": sorted(detected),
        "added": added,
        "removed": removed,
        "updated": bool(added or removed),
        "package_count": inventory.get("package_count", 0),
    }


_SESSION_DOMAINS = ("window_managers", "desktop_environments", "greeters")
_GREETER_BY_UNIT = {
    "sddm.service": "sddm",
    "gdm.service": "gdm",
    "greetd.service": "greetd",
}


def detect_installed_session_components(
    catalog: dict = CONFIG,
    runner=subprocess.run,
    system_root: Path = Path("/"),
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Match supported sessions and greeters against pacman's local database."""
    patches_dir = _inventory_patch_root(patches_dir)
    try:
        result = runner(
            ["pacman", "-Qq"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return {
            "available": False,
            "components": {domain: [] for domain in _SESSION_DOMAINS},
            "default_greeter": None,
            "package_count": 0,
        }

    if result.returncode != 0:
        return {
            "available": False,
            "components": {domain: [] for domain in _SESSION_DOMAINS},
            "default_greeter": None,
            "package_count": 0,
        }

    installed_packages = {
        line.strip() for line in (result.stdout or "").splitlines() if line.strip()
    }
    components = {}
    for domain in _SESSION_DOMAINS:
        options = catalog.get("domains", {}).get(domain, {}).get("options", {})
        components[domain] = sorted(
            identifier
            for identifier, option in options.items()
            if (packages := packages_from_add_patches(
                option.get("patches", {}).get("add", []),
                patches_dir=patches_dir,
            ))
            and set(packages).issubset(installed_packages)
        )

    default_greeter = None
    root = Path(system_root)
    display_manager = root / "etc/systemd/system/display-manager.service"
    try:
        if display_manager.is_symlink():
            link_target = display_manager.readlink()
            unit_path = (
                root / link_target.relative_to("/")
                if link_target.is_absolute()
                else display_manager.parent / link_target
            )
            # A dangling alias is stale configuration, not an active greeter.
            # Resolve the alias inside the inspected system root so tests and
            # fresh-install target inventories never consult the host's units.
            if unit_path.is_file():
                default_greeter = _GREETER_BY_UNIT.get(link_target.name)
    except OSError:
        pass

    return {
        "available": True,
        "components": components,
        "default_greeter": default_greeter,
        "package_count": len(installed_packages),
    }


def reconcile_installed_session_components(
    store: ConfigStore | None = None,
    catalog: dict = CONFIG,
    runner=subprocess.run,
    system_root: Path = Path("/"),
    patches_dir: Path = DEFAULT_PATCHES_DIR,
) -> dict:
    """Persist detected session packages and the active display-manager alias."""
    require_administrator_caller()
    store = store or ConfigStore()
    system, _ = store.load_system()
    inventory = detect_installed_session_components(
        catalog=catalog,
        runner=runner,
        system_root=system_root,
        patches_dir=patches_dir,
    )
    if not inventory.get("available"):
        return {
            "available": False,
            "components": {domain: [] for domain in _SESSION_DOMAINS},
            "added": {domain: [] for domain in _SESSION_DOMAINS},
            "removed": {domain: [] for domain in _SESSION_DOMAINS},
            "default_greeter": None,
            "updated": False,
            "package_count": inventory.get("package_count", 0),
        }

    installed = system.setdefault("installed", {})
    added = {}
    removed = {}
    updated = False
    for domain in _SESSION_DOMAINS:
        current = set(installed.get(domain, []))
        detected = set(inventory["components"].get(domain, []))
        added[domain] = sorted(detected - current)
        removed[domain] = sorted(current - detected)
        if current != detected:
            installed[domain] = sorted(detected)
            updated = True

    default_greeter = inventory.get("default_greeter") or ""
    settings = system.setdefault("settings", {})
    session_settings = settings.setdefault("sessions", {})
    if session_settings.get("default_greeter", "") != default_greeter:
        session_settings["default_greeter"] = default_greeter
        updated = True

    if updated:
        store.save_system(system)

    return {
        "available": True,
        "components": inventory["components"],
        "added": added,
        "removed": removed,
        "default_greeter": default_greeter,
        "updated": updated,
        "package_count": inventory.get("package_count", 0),
    }
