"""Template planning and application."""
from copy import deepcopy
import os

from .catalog import CONFIG
from .patches import dispatch_explicit_batch
from .store import ConfigStore
from .users import resolve_user_context
from .validation import SYSTEM_DOMAINS, validate_template


def _merge_dict(target: dict, updates: dict) -> dict:
    result = deepcopy(target)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_dict(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def build_plan(template: dict) -> dict:
    validate_template(template)
    patches = []
    system_changes = {domain: {"add": [], "remove": []} for domain in SYSTEM_DOMAINS}

    for action in ("add", "remove"):
        for domain, identifiers in template.get("system", {}).get(action, {}).items():
            for identifier in identifiers:
                definition = CONFIG["domains"][domain]["options"][identifier]
                system_changes[domain][action].append(identifier)
                selected = definition.get("patches", {}).get(action, [])
                if isinstance(selected, str):
                    selected = [selected]
                patches.extend(selected)

    return {
        "schema_version": 1,
        "patches": patches,
        "system_changes": system_changes,
        "system_settings": deepcopy(template.get("system", {}).get("settings", {})),
        "preference_changes": deepcopy(template.get("preferences", {})),
    }


def apply_template(
    template: dict,
    store: ConfigStore | None = None,
    target_uid: int | None = None,
    patches_dir=None,
    patch_runner=None,
    dry_run: bool = False,
) -> dict:
    plan = build_plan(template)
    store = store or ConfigStore()

    has_system_changes = any(
        changes["add"] or changes["remove"]
        for changes in plan["system_changes"].values()
    ) or bool(plan["system_settings"])
    preference_changes = plan["preference_changes"]
    has_preference_changes = bool(preference_changes)

    if has_system_changes and not dry_run and os.geteuid() != 0:
        raise PermissionError("system configuration changes require administrator privileges")

    context = resolve_user_context(target_uid) if has_preference_changes else None
    system_config, _ = store.load_system()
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

    if has_system_changes:
        installed = system_config["installed"]
        for domain, changes in plan["system_changes"].items():
            current = list(installed.get(domain, []))
            for identifier in changes["remove"]:
                current = [item for item in current if item != identifier]
            for identifier in changes["add"]:
                if identifier not in current:
                    current.append(identifier)
            installed[domain] = current
        system_config["settings"] = _merge_dict(
            system_config.get("settings", {}),
            plan["system_settings"],
        )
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
