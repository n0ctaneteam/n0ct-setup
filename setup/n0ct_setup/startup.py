"""Per-session startup reconciliation."""
import os

from .store import ConfigStore
from .users import current_user_context
from .xdg import apply_xdg_defaults


def run_startup(store: ConfigStore | None = None, runner=None, dry_run: bool = False) -> list[str]:
    """Apply system defaults plus the current account's preference overrides.

    Startup runs as the logged-in desktop user. Account identity and home paths
    are resolved from the OS at runtime and are never read from JSON fields.
    """
    context = current_user_context()
    store = store or ConfigStore()
    system_config, system_exists = store.load_system()
    preferences, preferences_exist = store.load_preferences(context)

    if not system_exists:
        return ["system configuration is not present; startup reconciliation skipped"]

    defaults = dict(system_config.get("settings", {}).get("xdg_defaults", {}))
    for mime_type, desktop_file in preferences.get("xdg_defaults", {}).items():
        # Keep explicit clears in the apply map: apply_xdg_defaults removes
        # the user's stored MIME override, allowing normal system XDG rules
        # to take effect instead of accidentally retaining an older choice.
        defaults[mime_type] = desktop_file

    if not defaults:
        if not preferences_exist and not system_config.get("settings", {}).get("xdg_defaults"):
            return ["no preferences or system XDG defaults are configured"]
        return ["no XDG defaults need applying"]

    environ = os.environ.copy()
    environ["HOME"] = str(context.home)
    environ.setdefault("XDG_CONFIG_HOME", str(context.home / ".config"))
    environ.setdefault("XDG_DATA_HOME", str(context.home / ".local/share"))
    kwargs = {"environ": environ, "dry_run": dry_run}
    if runner is not None:
        kwargs["runner"] = runner

    results = apply_xdg_defaults(defaults, context.home, **kwargs)
    if not results:
        results.append("no XDG defaults need applying")

    # System services and privileged settings are deployed by patches; they
    # must not be restarted or reconfigured on every desktop login.
    return results
