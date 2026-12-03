"""Single source of truth for N0ctOS setup capabilities.

Domain options are intentionally empty in this foundation commit. Their
expressions will be added in the domain-definition phase.
"""
from copy import deepcopy

CONFIG = {
    "api_version": 1,
    "core": {
        "audio": {"provider": "pipewire", "configurable": False},
        "bluetooth": {"provider": "bluez", "configurable": False},
        "network": {
            "default": "NetworkManager",
            "wifi_fallback": "iwd",
            "configurable": False,
        },
    },
    "domains": {
        "environments": {"scope": "system", "selection": "multiple", "advanced": False, "options": {}},
        "sessions": {"scope": "system", "selection": "multiple", "advanced": False, "options": {}},
        "applications": {"scope": "system", "selection": "multiple", "advanced": False, "options": {}},
        "power_profiles": {"scope": "system", "selection": "single", "advanced": False, "options": {}},
        "automatic_updates": {"scope": "system", "selection": "single", "advanced": False, "options": {}},
        "zram": {"scope": "system", "selection": "single", "advanced": False, "options": {}},
        "hardware": {
            "scope": "system", "selection": "automatic-or-manual",
            "advanced": True, "default": "auto", "options": {},
        },
        "kernels": {
            "scope": "system", "selection": "multiple",
            "advanced": True, "default": ["linux-zen"], "options": {},
        },
        "security": {"scope": "system", "selection": "policy", "advanced": True, "options": {}},
        "services": {"scope": "system", "selection": "multiple", "advanced": True, "options": {}},
        "development": {"scope": "system", "selection": "multiple", "advanced": True, "options": {}},
        "keybindings": {
            "scope": "user", "selection": "frontend", "advanced": False,
            "cli_editable": False, "frontend_required": "Calamares", "options": {},
        },
    },
}


def export_catalog() -> dict:
    return deepcopy(CONFIG)
