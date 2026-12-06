"""Template planning and application."""
from copy import deepcopy

from .catalog import CONFIG
from .patches import dispatch_explicit_batch
from .resolver import resolve_selections
from .inventory import detect_installed_environment_components
from .power import apply_power_settings, enable_power_restore
from .store import ConfigStore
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
    installed_for_plan = deepcopy(system_config["installed"])
    if requested_environment_removes:
        inventory = detect_installed_environment_components()
        if inventory.get("available"):
            # Include manually installed packages only as a removal baseline.
            # Additions remain explicit so their ownership is recorded even if
            # the package happened to pre-exist.
            discovered = set(inventory.get("components", [])) - requested_environment_adds
            current = set(installed_for_plan.get("environments", []))
            current.update(discovered)
            installed_for_plan["environments"] = sorted(current)
    plan = build_plan(template, installed=installed_for_plan)

    # Explicit environment removals are also state removals. Do not rely solely
    # on resolver output here: stale ownership can survive a previous apply even
    # when the package-removal patch itself succeeds.
    has_environment_state_changes = bool(
        requested_environment_adds or requested_environment_removes
    )
    has_system_changes = any(
        changes["add"] or changes["remove"]
        for changes in plan["system_changes"].values()
    ) or bool(plan["system_settings"]) or has_environment_state_changes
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

        # Treat the UI's explicit environment removal list as authoritative for
        # ownership persistence. The package patch has already completed above;
        # failed removals therefore never reach this commit.
        if requested_environment_removes:
            removed = requested_environment_removes
            installed_state["environments"] = [
                item for item in installed_state.get("environments", [])
                if item not in removed
            ]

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
        system_config["settings"] = merged_settings
        store.save_system(system_config)

    if context is not None:
        current_defaults = dict(preferences.get("xdg_defaults", {}))
        for mime_type, desktop_file in preference_changes.get("xdg_defaults", {}).items():
            if desktop_file is None:
                current_defaults.pop(mime_type, None)
            else:
                current_defaults[mime_type] = desktop_file
        preferences["xdg_defaults"] = current_defaults
        preferences["keybindings"] = _merge_dict(
            preferences.get("keybindings", {}),
            preference_changes.get("keybindings", {}),
        )
        store.save_preferences(preferences, context)

    plan["dry_run"] = False
    return plan
