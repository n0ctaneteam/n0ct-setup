"""Hardware-specific driver profiles backed by N0ctOS patch files.

This module intentionally stores compatibility metadata and patch references,
never duplicated package names. Package operations are read from the YAML files.
"""
import re
import subprocess
from pathlib import Path

from .hardware import PCI_VENDOR_NAMES
from .patches import dispatch_explicit_batch, packages_from_add_patches
from .paths import DEFAULT_PATCHES_DIR
from .store import ConfigStore
from .users import require_administrator_caller


_DRIVER_PROFILES = {
    "cpu": {
        "GenuineIntel": [
            {
                "id": "intel-microcode",
                "label": "Intel microcode",
                "description": "Vendor microcode updates for Intel processors.",
                "patch": "drivers/cpu/intel-microcode",
            },
        ],
        "AuthenticAMD": [
            {
                "id": "amd-microcode",
                "label": "AMD microcode",
                "description": "Vendor microcode updates for AMD processors.",
                "patch": "drivers/cpu/amd-microcode",
            },
        ],
    },
    "gpu": {
        "0x8086": [
            {
                "id": "intel-graphics",
                "label": "Intel graphics stack",
                "description": "Mesa Vulkan support for Intel graphics.",
                "patch": "drivers/gpu/intel-graphics",
            },
        ],
        "0x1002": [
            {
                "id": "amd-graphics",
                "label": "AMD graphics stack",
                "description": "Mesa Vulkan support for AMD Radeon graphics.",
                "patch": "drivers/gpu/amd-graphics",
            },
        ],
        "0x10de": [
            {
                "id": "nvidia-open",
                "label": "NVIDIA open kernel modules",
                "description": "Arch's current open DKMS kernel modules for Turing and newer GPUs.",
                "patch": "drivers/gpu/nvidia-open",
            },
        ],
    },
}


def _patch_root(patches_dir: Path | None = None) -> Path:
    root = Path(patches_dir or DEFAULT_PATCHES_DIR)
    if root.is_dir():
        return root
    # Unit tests and source-tree CLI smoke tests run before package install.
    source_root = Path(__file__).resolve().parent.parent / "patches"
    return source_root if source_root.is_dir() else root


def _run_package_query(runner, arguments: list[str]) -> set[str]:
    try:
        result = runner(
            arguments,
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if result.returncode != 0:
        return set()
    return {line.strip().split()[0] for line in (result.stdout or "").splitlines() if line.strip()}


def _nvidia_generation(product: str) -> str:
    """Conservatively classify NVIDIA products before offering a driver.

    Arch's current open module packages support Turing and newer generations.
    Pascal/Maxwell and older cards need legacy branches, which are intentionally
    not installed automatically by this setup profile.
    """
    name = (product or "").casefold()

    modern_patterns = (
        r"\brtx\b",
        r"\bgtx\s*16[0-9]{2}\b",
        r"\bquadro\s*t[0-9]{3,4}\b",
        r"\btesla\s+t4\b",
        r"\brtx\s*a[0-9]{3,4}\b",
        r"\b(?:a100|a30|a40|h100|h200|l40|l40s|b200)\b",
    )
    legacy_patterns = (
        r"\bgtx\s*(?:[5-9][0-9]{2}|10[0-9]{2})\b",
        r"\b(?:quadro|nvs)\s*[kmp][0-9]{3,4}\b",
        r"\btesla\s+[kmp][0-9]{3,4}\b",
        r"\bgeforce\s+gt\s*[0-9]{3,4}\b",
    )

    if any(re.search(pattern, name) for pattern in modern_patterns):
        return "turing-or-newer"
    if any(re.search(pattern, name) for pattern in legacy_patterns):
        return "legacy"
    return "unknown"


def _vendor_profiles(
    category: str,
    vendor_id: str | None,
    product: str = "",
) -> list[dict]:
    profiles = list(_DRIVER_PROFILES.get(category, {}).get(vendor_id or "", []))
    if category == "gpu" and vendor_id == "0x10de":
        if _nvidia_generation(product) != "turing-or-newer":
            return []
    return profiles


def detect_driver_cards(
    hardware: dict,
    runner=subprocess.run,
    patches_dir: Path | None = None,
    system_config: dict | None = None,
    mode: str = "modify",
) -> list[dict]:
    """Build compact, hardware-specific cards using actual patch package data."""
    if mode not in {"install", "modify"}:
        raise ValueError("driver inventory mode must be 'install' or 'modify'")
    root = _patch_root(patches_dir)
    installed = _run_package_query(runner, ["pacman", "-Qq"]) if mode == "modify" else set()
    outdated = _run_package_query(runner, ["pacman", "-Qu"]) if mode == "modify" else set()
    settings = (system_config or {}).get("settings", {}).get("drivers", {}) if mode == "modify" else {}
    if not isinstance(settings, dict):
        settings = {}

    def option_rows(category: str, vendor_id: str | None, product: str) -> list[dict]:
        rows = []
        compatible_profiles = _vendor_profiles(category, vendor_id, product)
        for profile in compatible_profiles:
            patch = profile["patch"] + ".add.yaml"
            packages = packages_from_add_patches([patch], patches_dir=root)
            recommended = bool(
                category == "gpu"
                and profile is compatible_profiles[0]
            ) or bool(category == "cpu" and profile is compatible_profiles[0])
            rows.append({
                "id": profile["id"],
                "label": profile["label"] + (" · Recommended" if recommended else ""),
                "description": profile["description"],
                "packages": packages,
                "recommended": recommended,
                "installed": bool(packages) and set(packages).issubset(installed),
            })
        return rows

    def make_card(
        card_id: str,
        category: str,
        label: str,
        icon: str,
        vendor: str,
        product: str,
        driver: str | None,
        vendor_id: str | None = None,
        extra_state: str | None = None,
    ) -> dict:
        options = option_rows(category, vendor_id, product)
        saved = settings.get(card_id)
        active = next((item for item in options if item["id"] == saved), None)
        if active is None:
            active = next((item for item in options if item["installed"]), None)
        selected_id = active["id"] if active else ""
        recommended_option = next((item for item in options if item["recommended"]), None)
        recommended_id = recommended_option["id"] if recommended_option else ""
        selected = active or recommended_option
        packages = selected["packages"] if selected else []
        update_packages = [name for name in packages if name in installed and name in outdated]
        updates_available = bool(update_packages)

        if extra_state:
            state = extra_state
        elif mode == "install" and category == "cpu":
            microcode = hardware.get("cpu", {}).get("microcode")
            state = f"Detected · live microcode {microcode}" if microcode else "CPU detected · target not installed"
        elif mode == "install":
            state = f"Live session driver · {driver}" if driver else "Hardware detected · target not installed"
        elif category == "cpu":
            state = "Microcode loaded" if hardware.get("cpu", {}).get("microcode") else (
                "Package installed" if active else "Recommended package missing"
            )
        else:
            state = f"Running · {driver}" if driver else "No kernel driver bound"

        nvidia_generation = _nvidia_generation(product) if category == "gpu" and vendor_id == "0x10de" else ""
        issue = (
            (category == "gpu" and vendor_id == "0x10de" and (not options or (mode == "modify" and not active)))
            or (mode == "modify" and category in {"gpu", "network", "audio"} and not driver)
        )
        issue_text = (
            "Legacy NVIDIA GPU detected. The current official open driver is not compatible; no unverified legacy package will be offered."
                if category == "gpu" and vendor_id == "0x10de" and nvidia_generation == "legacy"
            else "Could not identify this NVIDIA GPU generation. No driver package is offered without a compatibility match."
                if category == "gpu" and vendor_id == "0x10de" and nvidia_generation == "unknown"
            else "NVIDIA open kernel modules are recommended for this GPU, but no compatible profile is installed."
                if category == "gpu" and vendor_id == "0x10de" and mode == "modify" and not active
            else "No kernel driver is currently bound" if category in {"gpu", "network", "audio"} and not driver
            else ""
        )
        return {
            "id": card_id,
            "category": category,
            "nvidiaGeneration": nvidia_generation,
            "label": label,
            "icon": icon,
            "vendor": vendor or "Unknown vendor",
            "product": product or "Unknown device",
            "driver": driver or "",
            "state": state,
            "issue": issue,
            "issueText": issue_text,
            "options": options,
            "selectedId": selected_id,
            "recommendedId": recommended_id,
            "packages": packages,
            "packageLabel": ", ".join(packages) if packages else (
                "Choose a compatible NVIDIA driver" if category == "gpu" and vendor_id == "0x10de"
                else f"Kernel module · {driver}" if driver
                else "Kernel-managed"
            ),
            "updatePackages": update_packages,
            "updatesAvailable": updates_available,
            "canUpdate": bool(update_packages),
            "canChoose": bool(options),
            "canDisable": bool(selected_id and selected),
        }

    cards = []
    cpu = hardware.get("cpu", {})
    cpu_vendor = cpu.get("vendor_id")
    cpu_name = (
        "Intel" if cpu_vendor == "GenuineIntel"
        else "AMD" if cpu_vendor == "AuthenticAMD"
        else "Unknown vendor"
    )
    cards.append(make_card(
        "cpu", "cpu", "Processor", "cpu", cpu_name,
        cpu.get("brand", "Processor"), None, cpu_vendor,
        "Microcode " + cpu.get("microcode", "") if cpu.get("microcode") else None,
    ))

    for device in hardware.get("pci_devices", []):
        device_type = device.get("type")
        if device_type == "display":
            cards.append(make_card(
                "gpu-" + device.get("address", "unknown"),
                "gpu",
                "Graphics",
                "gpu",
                device.get("vendor", PCI_VENDOR_NAMES.get(device.get("vendor_id"), "Unknown")),
                device.get("product", "Graphics adapter"),
                device.get("driver"),
                device.get("vendor_id"),
            ))
        elif device_type == "network":
            details = device.get("kind") or "Network adapter"
            interfaces = device.get("interfaces") or []
            if interfaces:
                details += " · " + ", ".join(interfaces)
            cards.append(make_card(
                "network-" + device.get("address", "unknown"),
                "network",
                "Internet",
                "network",
                device.get("vendor", "Unknown"),
                device.get("product", details),
                device.get("driver"),
                device.get("vendor_id"),
            ))
        elif device_type == "audio":
            cards.append(make_card(
                "audio-" + device.get("address", "unknown"),
                "audio",
                "Audio",
                "audio",
                device.get("vendor", "Unknown"),
                device.get("product", "Audio controller"),
                device.get("driver"),
                device.get("vendor_id"),
            ))

    for display in hardware.get("displays", []):
        cards.append(make_card(
            "display-" + display.get("id", display.get("name", "connected")),
            "display",
            "Display",
            "display",
            "Connected display",
            display.get("product", display.get("name", "Display output")),
            None,
            extra_state="Connected",
        ))

    for bluetooth in hardware.get("bluetooth", []):
        cards.append(make_card(
            "bluetooth-" + bluetooth.get("id", "controller"),
            "bluetooth",
            "Bluetooth",
            "bluetooth",
            "Bluetooth",
            bluetooth.get("name", "Bluetooth controller"),
            bluetooth.get("driver"),
            extra_state=bluetooth.get("status", "Detected"),
        ))

    return cards


def _profile_map() -> dict[str, dict]:
    return {
        profile["id"]: (category, profile)
        for category, vendors in _DRIVER_PROFILES.items()
        for profiles in vendors.values()
        for profile in profiles
    }


def _resolve_card_profiles(card_id: str, hardware: dict, patches_dir: Path) -> list[dict]:
    if card_id == "cpu":
        cpu = hardware.get("cpu", {})
        return _vendor_profiles("cpu", cpu.get("vendor_id"))
    if card_id.startswith("gpu-"):
        address = card_id.removeprefix("gpu-")
        for device in hardware.get("pci_devices", []):
            if device.get("type") == "display" and device.get("address") == address:
                return _vendor_profiles(
                    "gpu",
                    device.get("vendor_id"),
                    device.get("product", ""),
                )
    raise ValueError(f"unsupported or unavailable driver device: {card_id}")


def driver_patch_changes(
    requested: dict[str, str],
    current_settings: dict,
    hardware: dict,
    installed_packages: set[str],
    patches_dir: Path,
) -> tuple[list[str], dict]:
    """Resolve remove/add patch paths for a desired driver selection map."""
    profile_map = _profile_map()
    saved = current_settings.get("drivers", {}) if isinstance(current_settings, dict) else {}
    if not isinstance(saved, dict):
        saved = {}
    changes = []
    final = dict(saved)

    for card_id, profile_id in requested.items():
        compatible = _resolve_card_profiles(card_id, hardware, patches_dir)
        compatible_ids = {item["id"] for item in compatible}
        if profile_id != "disabled" and profile_id not in compatible_ids:
            raise ValueError(f"driver profile {profile_id!r} is not compatible with {card_id}")

        previous_id = saved.get(card_id, "")
        if not previous_id or previous_id == "disabled":
            if previous_id == "disabled":
                previous_id = ""
            else:
                for option in compatible:
                    package_names = packages_from_add_patches(
                        [option["patch"] + ".add.yaml"], patches_dir=patches_dir
                    )
                    if package_names and set(package_names).issubset(installed_packages):
                        previous_id = option["id"]
                        break

        if previous_id == profile_id:
            if profile_id != "disabled":
                final[card_id] = profile_id
            continue

        previous = profile_map.get(previous_id)
        if previous:
            old_profile = previous[1]
            old_packages = packages_from_add_patches(
                [old_profile["patch"] + ".add.yaml"], patches_dir=patches_dir
            )
            # Never remove a driver package set that is not actually installed.
            if old_packages and set(old_packages).issubset(installed_packages):
                changes.append(old_profile["patch"] + ".remove.yaml")

        if profile_id != "disabled":
            selected = profile_map[profile_id][1]
            changes.append(selected["patch"] + ".add.yaml")
            final[card_id] = profile_id
        else:
            final[card_id] = "disabled"

    return changes, final


def apply_driver_choice(
    card_id: str,
    profile_id: str,
    store: ConfigStore | None = None,
    runner=subprocess.run,
    patches_dir: Path | None = None,
) -> dict:
    """Apply a validated driver profile through its N0ctOS patch files."""
    require_administrator_caller()
    store = store or ConfigStore()
    root = _patch_root(patches_dir)
    system, _ = store.load_system()
    from .hardware import detect_hardware

    hardware = detect_hardware(runner=runner)
    installed = _run_package_query(runner, ["pacman", "-Qq"])
    changes, final = driver_patch_changes(
        {card_id: profile_id},
        system.get("settings", {}),
        hardware,
        installed,
        root,
    )
    if not changes:
        return {"changed": False, "card": card_id, "profile": final.get(card_id, "")}

    dispatch_explicit_batch(changes, patches_dir=root, runner=runner)
    system.setdefault("settings", {})["drivers"] = final
    store.save_system(system)
    return {"changed": True, "card": card_id, "profile": final.get(card_id, "")}
