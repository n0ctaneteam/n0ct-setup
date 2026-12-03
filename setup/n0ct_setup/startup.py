"""Per-session startup reconciliation."""
import os

from .store import ConfigStore
from .users import current_user_context
from .xdg import apply_xdg_defaults


def run_startup(store: ConfigStore | None = None, runner=None, dry_run: bool = False) -> list[str]:
    """Read system state and this account's preferences, then apply XDG defaults.

    Startup runs inside the logged-in user's session, not as root. This makes
    the process naturally operate on the correct home without storing account
    details in configuration.
    """
    context = current_user_context()
    store = store or ConfigStore()
    system_config, system_exists = store.load_system()
    preferences, preferences_exist = store.load_preferences(context)

    if not system_exists:
        return ["system configuration is not present; startup reconciliation skipped"]
    if not preferences_exist:
        return ["no preferences are configured for this session; nothing to apply"]

    environ = os.environ.copy()
    environ["HOME"] = str(context.home)
    kwargs = {"environ": environ, "dry_run": dry_run}
    if runner is not None:
        kwargs["runner"] = runner

    results = apply_xdg_defaults(preferences.get("xdg_defaults", {}), context.home, **kwargs)
    if not results:
        results.append("no XDG defaults need applying")

    # System services are configured by deployment patches, not restarted
    # during every user login.
    _ = system_config
    return results
