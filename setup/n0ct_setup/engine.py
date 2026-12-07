"""Template planning and application."""
from copy import deepcopy
import os
import subprocess
from pathlib import Path

from .catalog import CONFIG
from .patches import dispatch_explicit_batch
from .resolver import resolve_selections
from .inventory import (
    detect_installed_application_components,
    detect_installed_environment_components,
    detect_installed_session_components,
)
from .sessions import set_default_greeter
from .power import apply_power_settings, enable_power_restore
from .zram import apply_zram_settings, normalize_zram_settings
from .store import ConfigStore
from .paths import DEFAULT_PATCHES_DIR
from .xdg import apply_xdg_defaults
from .users import require_administrator_caller, resolve_user_context
from .validation import SYSTEM_DOMAINS, validate_template


def _merge_dict(target: dict, updates: dict) -> dict:
    result = deepcopy(target)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_dict(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def build_plan(template: dict, installed: dict | None = None, catalog: dict = CONFIG) -> dict:
    validate_template(template, catalog=catalog)
    system = template.get("system", {})
    resolved = resolve_selections(
        system.get("add", {}),
        system.get("remove", {}),
        installed=installed or {},
        catalog=catalog,
    )
    system_changes = {
        domain: {"add": [], "remove": []}
        for domain in SYSTEM_DOMAINS
    }
    for action in ("add", "remove"):
        for domain, identifiers in resolved[action].items():
            system_changes[domain][action].extend(identifiers)

    return {
        "schema_version": 1,
        "patches": resolved["patches"],
        "system_changes": system_changes,
        "system_settings": deepcopy(system.get("settings", {})),
        "preference_changes": deepcopy(template.get("preferences", {})),
        "resolution": {
            "add_order": resolved["add_order"],
            "remove_order": resolved["remove_order"],
        },
    }


def apply_template(
    template: dict,
    store: ConfigStore | None = None,
    target_uid: int | None = None,
    patches_dir=None,
    patch_runner=None,
    dry_run: bool = False,
    target_system: bool = False,
) -> dict:
    store = store or ConfigStore()
    system_config, _ = store.load_system()
    system_request = template.get("system", {})
    requested_environment_adds = set(system_request.get("add", {}).get("environments", []))
    requested_environment_removes = set(system_request.get("remove", {}).get("environments", []))
    requested_application_adds = set(system_request.get("add", {}).get("applications", []))
    requested_application_removes = set(system_request.get("remove", {}).get("applications", []))
    session_domains = ("window_managers", "desktop_environments", "greeters")
    requested_session_adds = {
        domain: set(system_request.get("add", {}).get(domain, []))
        for domain in session_domains
    }
    requested_session_removes = {
        domain: set(system_request.get("remove", {}).get(domain, []))
        for domain in session_domains
    }
    has_session_state_changes = any(
        requested_session_adds[domain] or requested_session_removes[domain]
        for domain in session_domains
    )

    installed_for_plan = deepcopy(system_config["installed"])
    session_inventory = {
        "available": False,
        "components": {domain: [] for domain in session_domains},
    }

    if requested_application_adds or requested_application_removes:
        application_inventory = detect_installed_application_components(
            runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
        )
        if not application_inventory.get("available"):
            raise RuntimeError(
                "Could not verify installed browser packages. Refusing to apply browser changes against stale system.json state."
            )
        installed_for_plan["applications"] = sorted(
            set(application_inventory.get("components", []))
        )

    if requested_environment_adds or requested_environment_removes:
        inventory = detect_installed_environment_components(
            runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
        )
        if not inventory.get("available"):
            raise RuntimeError(
                "Could not verify installed environment packages. Refusing to apply environment changes against stale system.json state."
            )
        # The package database, not stale system.json ownership, defines
        # what can currently be removed or retained.
        installed_for_plan["environments"] = sorted(
            set(inventory.get("components", []))
        )

    if has_session_state_changes:
        session_inventory = detect_installed_session_components(
            runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
        )
        if not session_inventory.get("available"):
            raise RuntimeError(
                "Could not verify installed sessions and greeters. Refusing to apply session changes against stale system.json state."
            )
        for domain in session_domains:
            installed_for_plan[domain] = sorted(
                set(session_inventory.get("components", {}).get(domain, []))
            )

    plan = build_plan(template, installed=installed_for_plan)

    # Driver selections from the fresh-install Drivers page are resolved into
    # the same explicit patch batch as catalogue-backed package changes.
    requested_driver_profiles = plan["system_settings"].get("drivers", {})
    if requested_driver_profiles:
        from .drivers import _patch_root, _run_package_query, driver_patch_changes
        from .hardware import detect_hardware

        driver_root = _patch_root(patches_dir)
        package_runner = patch_runner or subprocess.run
        hardware = detect_hardware(runner=package_runner)
        installed_driver_packages = _run_package_query(
            package_runner, ["pacman", "-Qq"]
        )
        driver_patches, final_driver_profiles = driver_patch_changes(
            requested_driver_profiles,
            system_config.get("settings", {}),
            hardware,
            installed_driver_packages,
            driver_root,
        )
        plan["patches"] = list(dict.fromkeys(plan["patches"] + driver_patches))
        plan["system_settings"]["drivers"] = final_driver_profiles

    # ZRAM settings are kept separate from package ownership. The one-shot
    # apply flag is consumed here and never written into system.json.
    zram_changes_requested = bool(
        plan["system_changes"].get("zram", {}).get("add")
        or plan["system_changes"].get("zram", {}).get("remove")
        or "zram" in plan["system_settings"]
    )
    zram_apply_now = False
    if zram_changes_requested:
        raw_zram_settings = deepcopy(plan["system_settings"].get("zram", {}))
        zram_apply_now = raw_zram_settings.pop("_apply_now", False)
        if not isinstance(zram_apply_now, bool):
            raise ValueError("system.settings.zram.apply_now must be a boolean")
        plan["system_settings"]["zram"] = normalize_zram_settings(raw_zram_settings)

    # Explicit environment removals are also state removals. Do not rely solely
    # on resolver output here: stale ownership can survive a previous apply even
    # when the package-removal patch itself succeeds.
    has_environment_state_changes = bool(
        requested_environment_adds or requested_environment_removes
    )
    has_system_changes = any(
        changes["add"] or changes["remove"]
        for changes in plan["system_changes"].values()
    ) or bool(plan["system_settings"]) or has_environment_state_changes or has_session_state_changes

    session_settings = plan["system_settings"].get("sessions", {})
    if "default_greeter" in session_settings:
        default_greeter = session_settings.get("default_greeter") or ""
        final_greeters = set(installed_for_plan.get("greeters", []))
        final_greeters.difference_update(plan["system_changes"]["greeters"]["remove"])
        final_greeters.update(plan["system_changes"]["greeters"]["add"])
        if default_greeter and default_greeter not in final_greeters:
            raise ValueError(
                f"default greeter {default_greeter!r} must be selected and installed"
            )
    preference_changes = plan["preference_changes"]
    has_preference_changes = bool(preference_changes)

    if has_system_changes and not dry_run:
        require_administrator_caller()

    context = resolve_user_context(target_uid) if has_preference_changes else None
    preferences = store.load_preferences(context)[0] if context is not None else None

    dispatcher_kwargs = {}
    if patches_dir is not None:
        dispatcher_kwargs["patches_dir"] = patches_dir
    if patch_runner is not None:
        dispatcher_kwargs["runner"] = patch_runner

    if dry_run:
        # Ask n0ct-patch for its own diff/package preview too. No state is saved.
        if plan["patches"]:
            dispatch_explicit_batch(plan["patches"], dry_run=True, **dispatcher_kwargs)
        plan["dry_run"] = True
        return plan

    if plan["patches"]:
        dispatch_explicit_batch(plan["patches"], **dispatcher_kwargs)

    power_settings = plan["system_settings"].get("power")
    if power_settings is not None:
        if target_system:
            # Fresh-install execution runs inside the target chroot. Do not
            # write the installer's live sysfs; enable first-boot restoration.
            enable_power_restore(target_system=True)
        else:
            # Enable the boot restore before touching hardware so a successful
            # runtime apply is never left without its persistence mechanism.
            # The unit is guarded by ConditionPathExists and does nothing until
            # this config snapshot is written below.
            enable_power_restore()
            apply_power_settings(power_settings)

    if has_system_changes:
        installed_state = system_config["installed"]
        for domain, changes in plan["system_changes"].items():
            current = list(installed_state.get(domain, []))
            for identifier in changes["remove"]:
                current = [item for item in current if item != identifier]
            for identifier in changes["add"]:
                if identifier not in current:
                    current.append(identifier)
            installed_state[domain] = current

        # Persist explicitly removed environment IDs only after n0ct-patch has
        # returned successfully. This also repairs stale state left by earlier
        # successful package removals.
        if requested_environment_removes:
            installed_state["environments"] = [
                item for item in installed_state.get("environments", [])
                if item not in requested_environment_removes
            ]

        # Re-query after n0ct-patch completes. The final local package
        # database is authoritative, so package removals performed outside the
        # UI are not resurrected by old system.json entries.
        if requested_application_adds or requested_application_removes:
            final_application_inventory = detect_installed_application_components(
                runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
            )
            if final_application_inventory.get("available"):
                installed_state["applications"] = sorted(
                    set(final_application_inventory.get("components", []))
                )
            else:
                raise RuntimeError(
                    "Browser packages changed, but their final installed state could not be verified. "
                    "The saved application ownership was not updated."
                )

        if requested_environment_adds or requested_environment_removes:
            final_environment_inventory = detect_installed_environment_components(
                runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
            )
            if not final_environment_inventory.get("available"):
                raise RuntimeError(
                    "Environment packages changed, but their final installed state could not be verified. "
                    "The saved environment ownership was not updated."
                )
            installed_state["environments"] = sorted(
                set(final_environment_inventory.get("components", []))
            )

        if has_session_state_changes:
            final_session_inventory = detect_installed_session_components(
                runner=patch_runner or subprocess.run, patches_dir=patches_dir or DEFAULT_PATCHES_DIR
            )
            if not final_session_inventory.get("available"):
                raise RuntimeError(
                    "Session packages changed, but their final installed state could not be verified. "
                    "The saved session ownership was not updated."
                )
            for domain in session_domains:
                installed_state[domain] = sorted(
                    set(final_session_inventory.get("components", {}).get(domain, []))
                )

        if "sessions" in plan["system_settings"] and "default_greeter" in session_settings:
            set_default_greeter(
                session_settings.get("default_greeter") or "",
                target_system=target_system,
            )

        merged_settings = _merge_dict(
            system_config.get("settings", {}),
            plan["system_settings"],
        )
        # Environment settings are a complete desired-state snapshot. Replacing
        # this subtree (rather than recursively merging it) lets users reset a
        # profile setting to its default and remove stale keys deterministically.
        if "environments" in plan["system_settings"]:
            merged_settings["environments"] = deepcopy(
                plan["system_settings"]["environments"]
            )
        if "power" in plan["system_settings"]:
            merged_settings["power"] = deepcopy(plan["system_settings"]["power"])
        if "sessions" in plan["system_settings"]:
            merged_settings["sessions"] = deepcopy(plan["system_settings"]["sessions"])
        if "zram" in plan["system_settings"]:
            merged_settings["zram"] = deepcopy(plan["system_settings"]["zram"])
        # Write the generator configuration before committing system.json.
        # If the drop-in cannot be written, the settings state remains unchanged.
        zram_runtime = None
        if zram_changes_requested:
            zram_runtime = apply_zram_settings(
                plan["system_settings"].get("zram", {}),
                enabled="enabled" in system_config.get("installed", {}).get("zram", []),
                apply_now=zram_apply_now and not target_system,
                root=Path("/"),
            )

        system_config["settings"] = merged_settings
        store.save_system(system_config)

        if zram_runtime is not None:
            plan["zram_runtime"] = zram_runtime

    if context is not None:
        current_defaults = dict(preferences.get("xdg_defaults", {}))
        xdg_changes = preference_changes.get("xdg_defaults", {})
        if xdg_changes:
            environ = os.environ.copy()
            environ["HOME"] = str(context.home)
            environ["XDG_CONFIG_HOME"] = str(context.home / ".config")
            environ["XDG_DATA_HOME"] = str(context.home / ".local/share")
            apply_xdg_defaults(
                xdg_changes,
                context.home,
                environ=environ,
                uid=context.uid,
                gid=context.gid,
            )

        for mime_type, desktop_file in xdg_changes.items():
            # Keep null as an explicit user override which suppresses a
            # system-wide default and lets the desktop choose its own handler.
            current_defaults[mime_type] = desktop_file
        preferences["xdg_defaults"] = current_defaults
        preferences["keybindings"] = _merge_dict(
            preferences.get("keybindings", {}),
            preference_changes.get("keybindings", {}),
        )
        store.save_preferences(preferences, context)

    plan["dry_run"] = False
    return plan
