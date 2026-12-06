"""Linux power, battery and CPU profile management."""
from pathlib import Path
import os
import re
import shutil
import subprocess


PROFILE_IDS = ("power-saver", "balanced", "performance")
SYSFS_ROOT = Path("/sys")
POWER_RESTORE_SERVICE = "n0ct-power-restore.service"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _integer(path: Path):
    try:
        return int(_read(path))
    except (TypeError, ValueError):
        return None


def _run(command, runner=subprocess.run, timeout=8):
    try:
        return runner(command, check=False, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def _parse_upower_info(text: str) -> dict:
    fields = {}
    for line in text.splitlines():
        stripped = line.strip()
        if ":" in stripped:
            key, value = stripped.split(":", 1)
            fields[key.strip().casefold().replace(" ", "_")] = value.strip()
    return fields


def _upower_batteries(runner=subprocess.run) -> list[dict]:
    listing = _run(["upower", "-e"], runner)
    if listing is None or listing.returncode != 0:
        return []
    devices = []
    for object_path in (listing.stdout or "").splitlines():
        object_path = object_path.strip()
        if not object_path or "/devices/" not in object_path:
            continue
        detail = _run(["upower", "-i", object_path], runner)
        if detail is None or detail.returncode != 0:
            continue
        fields = _parse_upower_info(detail.stdout or "")
        if fields.get("type", "").casefold() != "battery":
            continue
        match = re.search(r"(\d+(?:\.\d+)?)", fields.get("percentage", ""))
        percentage = round(float(match.group(1))) if match else None
        native_path = fields.get("native_path", "")
        vendor, model = fields.get("vendor", ""), fields.get("model", "")
        name = " ".join(part for part in (vendor, model) if part).strip()
        if not name:
            name = native_path or object_path.rsplit("/", 1)[-1].replace("_", " ")
        devices.append({
            "id": native_path or object_path,
            "name": name,
            "native_path": native_path,
            "kind": "battery",
            "source": "upower",
            "internal": native_path.upper().startswith("BAT"),
            "percentage": percentage,
            "status": fields.get("state", "unknown"),
            "time_to_empty": fields.get("time_to_empty", ""),
            "time_to_full": fields.get("time_to_full", ""),
            "energy_full": fields.get("energy_full", ""),
            "energy_rate": fields.get("energy_rate", ""),
            "technology": fields.get("technology", ""),
            "threshold_supported": False,
            "threshold_start": None,
            "threshold_end": None,
        })
    return devices


def _bluez_batteries(runner=subprocess.run) -> list[dict]:
    """Read Bluetooth accessory battery percentages exposed by BlueZ Battery1."""
    tree = _run(["busctl", "--system", "tree", "org.bluez"], runner, timeout=5)
    if tree is None or tree.returncode != 0:
        return []

    object_paths = sorted(set(re.findall(
        r"/org/bluez/hci[0-9]+/dev_[A-Fa-f0-9_]+",
        tree.stdout or "",
    )))
    devices = []
    for object_path in object_paths:
        percentage_result = _run([
            "busctl", "--system", "get-property", "org.bluez",
            object_path, "org.bluez.Battery1", "Percentage",
        ], runner, timeout=3)
        if percentage_result is None or percentage_result.returncode != 0:
            continue
        match = re.search(r"\\by\\s+(\\d+)\\b", percentage_result.stdout or "")
        if not match:
            continue

        alias_result = _run([
            "busctl", "--system", "get-property", "org.bluez",
            object_path, "org.bluez.Device1", "Alias",
        ], runner, timeout=3)
        alias_match = re.search(r'\\bs\\s+"(.*)"\\s*    # Check the sysfs mode bits instead of os.access(): the installer usually
    # runs as root, and access(2) can report writable even for an interface
    # that the kernel deliberately publishes as read-only.
    try:
        return bool(path.stat().st_mode & 0o222)
    except OSError:
        return False


def _threshold_attributes(path: Path) -> tuple[str | None, str | None]:
    start = next((name for name in (
        "charge_control_start_threshold", "charge_start_threshold"
    ) if (path / name).is_file() and _sysfs_attribute_writable(path / name)), None)
    end = next((name for name in (
        "charge_control_end_threshold", "charge_stop_threshold"
    ) if (path / name).is_file() and _sysfs_attribute_writable(path / name)), None)
    return start, end


def _conservation_control(sys_root: Path, battery_path: Path) -> dict:
    # The generic power-supply ABI added charge_type/charge_types. Long_Life
    # is a firmware-defined conservation mode; it is not an arbitrary limit.
    available_types = _read(battery_path / "charge_types").replace("[", "").replace("]", "").split()
    if (
        "Long_Life" in available_types
        and "Standard" in available_types
        and (battery_path / "charge_type").is_file()
        and _sysfs_attribute_writable(battery_path / "charge_type")
    ):
        current_value = _read(battery_path / "charge_type")
        active = re.search(r"\[([^\]]+)\]", current_value)
        current = active.group(1) if active else current_value.split()[0] if current_value else ""
        return {
            "supported": True,
            "control": "charge_type",
            "enabled": current == "Long_Life",
            "path": str(battery_path / "charge_type"),
        }

    # Older ideapad_laptop kernels expose the conservation toggle on VPC2004.
    candidates = list((sys_root / "bus/platform/devices").glob("VPC2004:*/conservation_mode"))
    candidates.extend((sys_root / "bus/platform/drivers/ideapad_acpi").glob("VPC2004:*/conservation_mode"))
    for path in candidates:
        if not _sysfs_attribute_writable(path):
            continue
        current = _read(path)
        if current in ("0", "1"):
            return {
                "supported": True,
                "control": "conservation_mode",
                "enabled": current == "1",
                "path": str(path),
            }

    return {"supported": False, "control": "", "enabled": False, "path": ""}


def _sysfs_batteries(sys_root: Path) -> list[dict]:
    root = sys_root / "class" / "power_supply"
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    batteries = []
    for entry in entries:
        if _read(entry / "type").casefold() != "battery":
            continue
        start_attr, end_attr = _threshold_attributes(entry)
        start_value = _integer(entry / start_attr) if start_attr else None
        end_value = _integer(entry / end_attr) if end_attr else None
        threshold_supported = bool(start_attr and end_attr and start_value is not None and end_value is not None)
        conservation = _conservation_control(sys_root, entry)
        manufacturer, model = _read(entry / "manufacturer"), _read(entry / "model_name")
        name = " ".join(part for part in (manufacturer, model) if part).strip() or entry.name
        batteries.append({
            "id": entry.name,
            "name": name,
            "native_path": entry.name,
            "kind": "laptop" if entry.name.upper().startswith("BAT") else "battery",
            "source": "sysfs",
            "internal": _read(entry / "scope").casefold() == "system" or entry.name.upper().startswith("BAT"),
            "percentage": _integer(entry / "capacity"),
            "status": _read(entry / "status") or "unknown",
            "time_to_empty": "",
            "time_to_full": "",
            "energy_full": "",
            "energy_rate": "",
            "technology": _read(entry / "technology"),
            "threshold_supported": threshold_supported,
            "threshold_start": start_value,
            "threshold_end": end_value,
            "threshold_start_attribute": start_attr,
            "threshold_end_attribute": end_attr,
            "conservation_supported": conservation["supported"],
            "conservation_enabled": conservation["enabled"],
            "conservation_control": conservation["control"],
            "conservation_path": conservation["path"],
            "manufacturer": manufacturer,
            "model": model,
            "cycle_count": _integer(entry / "cycle_count"),
            "energy_now": _integer(entry / "energy_now"),
            "energy_full_uwh": _integer(entry / "energy_full"),
            "power_now": _integer(entry / "power_now"),
        })
    return batteries


def _cpu_inventory(sys_root: Path) -> dict:
    root = sys_root / "devices" / "system" / "cpu" / "cpufreq"
    policies = []
    governors, epp_values = set(), set()
    try:
        entries = sorted(root.glob("policy[0-9]*"), key=lambda item: item.name)
    except OSError:
        entries = []
    for entry in entries:
        available_governors = _read(entry / "scaling_available_governors").split()
        available_epp = _read(entry / "energy_performance_available_preferences").split()
        governors.update(available_governors)
        epp_values.update(available_epp)
        policies.append({
            "id": entry.name,
            "governor": _read(entry / "scaling_governor"),
            "available_governors": available_governors,
            "epp": _read(entry / "energy_performance_preference"),
            "available_epp": available_epp,
            "min_frequency": _integer(entry / "scaling_min_freq"),
            "max_frequency": _integer(entry / "scaling_max_freq"),
            "hardware_min_frequency": _integer(entry / "cpuinfo_min_freq"),
            "hardware_max_frequency": _integer(entry / "cpuinfo_max_freq"),
            "max_frequency_writable": (entry / "scaling_max_freq").exists(),
        })
    return {
        "policies": policies,
        "governors": sorted(governors),
        "epp_values": sorted(epp_values),
        "available": bool(policies),
    }


def _service_active(service: str, runner=subprocess.run) -> bool:
    result = _run(["systemctl", "is-active", "--quiet", service], runner, timeout=3)
    return bool(result and result.returncode == 0)


def _profile_capabilities(cpu: dict, runner=subprocess.run) -> dict:
    controller, current, profiles = "sysfs", "", []
    if shutil.which("powerprofilesctl"):
        result = _run(["powerprofilesctl", "get"], runner)
        listing = _run(["powerprofilesctl", "list"], runner)
        if result and result.returncode == 0:
            current = (result.stdout or "").strip()
            controller = "power-profiles-daemon"
            raw = (listing.stdout or "") if listing and listing.returncode == 0 else ""
            profiles = [
                profile for profile in PROFILE_IDS
                if re.search(rf"(?m)^\s*\*?\s*{re.escape(profile)}\s*:", raw)
                or profile == current
            ]
            if not profiles:
                profiles = [current] if current in PROFILE_IDS else []
    elif cpu["available"]:
        profiles = list(PROFILE_IDS)

    conflicts = []
    if _service_active("tlp.service", runner):
        conflicts.append("tlp")
    if _service_active("auto-cpufreq.service", runner):
        conflicts.append("auto-cpufreq")
    if conflicts:
        controller = "conflict"
    return {
        "controller": controller,
        "current_profile": current,
        "available_profiles": profiles,
        "profile_control_available": bool(profiles) and not conflicts,
        "conflicts": conflicts,
    }


def detect_power(sys_root: Path = SYSFS_ROOT, runner=subprocess.run) -> dict:
    """Return UPower peripherals plus sysfs battery/CPU data, without writes."""
    sys_root = Path(sys_root)
    sysfs_batteries = _sysfs_batteries(sys_root)
    upower_batteries = _upower_batteries(runner)
    # UPower handles most peripheral batteries, while BlueZ Battery1 covers
    # headsets/earbuds that are not exported as UPower device objects.
    bluetooth_batteries = _bluez_batteries(runner)
    known_paths = {item.get("native_path") for item in upower_batteries}
    upower_batteries.extend(
        item for item in bluetooth_batteries
        if item.get("native_path") not in known_paths
    )
    by_native = {item["native_path"]: item for item in upower_batteries if item.get("native_path")}
    batteries, used_upower = [], set()
    for item in sysfs_batteries:
        upower_item = by_native.get(item["native_path"])
        merged = dict(upower_item or {})
        merged.update(item)
        if upower_item:
            merged["name"] = upower_item.get("name") or merged["name"]
            merged["percentage"] = upower_item.get("percentage")
            merged["percentage"] = item["percentage"] if merged["percentage"] is None else merged["percentage"]
            merged["status"] = upower_item.get("status") or merged["status"]
            used_upower.add(item["native_path"])
        batteries.append(merged)
    batteries.extend(item for item in upower_batteries
                     if not item.get("native_path") or item["native_path"] not in used_upower)
    batteries.sort(key=lambda item: (not item.get("internal", False), item["name"].casefold()))
    cpu = _cpu_inventory(sys_root)
    capabilities = _profile_capabilities(cpu, runner)
    return {
        "schema_version": 1,
        "batteries": batteries,
        "cpu": cpu,
        "profiles": capabilities["available_profiles"],
        "current_profile": capabilities["current_profile"],
        "controller": capabilities["controller"],
        "profile_control_available": capabilities["profile_control_available"],
        "conflicts": capabilities["conflicts"],
        "side_effects": False,
    }


def _write_sysfs_text(path: Path, value: str, undo: list[tuple[Path, str]]) -> None:
    previous = _read(path)
    if previous == "":
        raise RuntimeError(f"cannot read current value of {path.name}")
    path.write_text(f"{value}\n", encoding="ascii")
    undo.append((path, previous))


def _write_sysfs(path: Path, value: int, undo: list[tuple[Path, str]]) -> None:
    _write_sysfs_text(path, str(value), undo)


def _rollback(undo: list[tuple[Path, str]]) -> None:
    for path, value in reversed(undo):
        try:
            path.write_text(value + "\n", encoding="ascii")
        except OSError:
            pass


def _apply_cpu(settings: dict, cpu: dict, sys_root: Path, undo: list) -> None:
    if not cpu["available"]:
        raise RuntimeError("no CPU frequency policies were detected")
    governor = settings.get("governor")
    epp = settings.get("epp")
    max_percent = settings.get("max_performance", 100)
    if isinstance(max_percent, bool) or not isinstance(max_percent, int) or not 20 <= max_percent <= 100:
        raise ValueError("CPU maximum performance must be an integer from 20 to 100")
    for policy in cpu["policies"]:
        path = sys_root / "devices/system/cpu/cpufreq" / policy["id"]
        if governor:
            if governor not in policy["available_governors"]:
                raise ValueError(f"CPU governor {governor!r} is not available on {policy['id']}")
            _write_sysfs(path / "scaling_governor", governor, undo)
        if epp:
            if epp not in policy["available_epp"]:
                raise ValueError(f"CPU energy preference {epp!r} is not available on {policy['id']}")
            _write_sysfs(path / "energy_performance_preference", epp, undo)
        if max_percent < 100:
            maximum = policy["hardware_max_frequency"]
            minimum = policy["min_frequency"]
            maximum_path = path / "scaling_max_freq"
            if not maximum or not maximum_path.exists():
                raise RuntimeError(f"{policy['id']} does not expose a writable maximum frequency")
            _write_sysfs(maximum_path, max(minimum or 0, maximum * max_percent // 100), undo)


def apply_power_settings(settings: dict, sys_root: Path = SYSFS_ROOT, runner=subprocess.run) -> dict:
    """Apply CPU/profile and supported firmware battery thresholds transactionally."""
    if not isinstance(settings, dict):
        raise ValueError("power settings must be an object")
    sys_root = Path(sys_root)
    detected = detect_power(sys_root, runner)
    conflicts = detected["conflicts"]
    if conflicts:
        raise RuntimeError(
            "cannot change profiles while conflicting power controller(s) are active: "
            + ", ".join(conflicts)
        )

    undo: list[tuple[Path, str]] = []
    old_profile = detected["current_profile"]
    profile_changed = False
    try:
        profile = settings.get("profile")
        if profile is not None:
            if profile not in PROFILE_IDS or profile not in detected["profiles"]:
                raise ValueError(f"power profile {profile!r} is not supported on this system")
            if detected["controller"] == "power-profiles-daemon":
                result = _run(["powerprofilesctl", "set", profile], runner)
                if result is None or result.returncode != 0:
                    detail = (result.stderr or "").strip() if result else "powerprofilesctl unavailable"
                    raise RuntimeError(f"could not change power profile: {detail}")
                profile_changed = True
            elif detected["controller"] == "sysfs":
                preferences = {
                    "power-saver": ("powersave", "power"),
                    "balanced": ("schedutil", "balance_performance"),
                    "performance": ("performance", "performance"),
                }
                preferred_governor, preferred_epp = preferences[profile]
                cpu = detected["cpu"]
                governor = settings.get("governor") or (
                    preferred_governor if all(
                        preferred_governor in p["available_governors"] for p in cpu["policies"]
                    ) else None
                )
                epp = settings.get("epp") or (
                    preferred_epp if all(preferred_epp in p["available_epp"] for p in cpu["policies"])
                    else None
                )
                _apply_cpu(
                    {"governor": governor, "epp": epp, "max_performance": settings.get("max_performance", 100)},
                    cpu, sys_root, undo
                )
            else:
                raise RuntimeError("no supported power-profile controller is available")

        cpu_settings = settings.get("cpu", {})
        if cpu_settings:
            if detected["controller"] != "sysfs":
                raise RuntimeError("manual CPU controls are managed by power-profiles-daemon or another controller")
            _apply_cpu(cpu_settings, detected["cpu"], sys_root, undo)

        ranges = settings.get("battery_ranges", {})
        if not isinstance(ranges, dict):
            raise ValueError("battery_ranges must be an object")
        for battery_id, value in ranges.items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", battery_id) or not isinstance(value, dict):
                raise ValueError(f"invalid battery range entry for {battery_id!r}")
            start, end = value.get("start"), value.get("end")
            if (
                isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, int) or not isinstance(end, int)
                or not 0 <= start < end <= 100
            ):
                raise ValueError(f"battery range for {battery_id} must satisfy 0 <= start < end <= 100")
            battery_path = sys_root / "class/power_supply" / battery_id
            if not battery_path.exists() or _read(battery_path / "type").casefold() != "battery":
                raise ValueError(f"battery {battery_id} is no longer available")
            start_attr, end_attr = _threshold_attributes(battery_path)
            if not start_attr or not end_attr:
                raise RuntimeError(f"battery {battery_id} firmware does not expose both charge thresholds")
            _write_sysfs(battery_path / start_attr, start, undo)
            _write_sysfs(battery_path / end_attr, end, undo)

        conservation = settings.get("battery_conservation", {})
        if not isinstance(conservation, dict):
            raise ValueError("battery_conservation must be an object")
        for battery_id, enabled in conservation.items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", battery_id) or not isinstance(enabled, bool):
                raise ValueError(f"invalid conservation-mode entry for {battery_id!r}")
            battery_path = sys_root / "class/power_supply" / battery_id
            if not battery_path.exists() or _read(battery_path / "type").casefold() != "battery":
                raise ValueError(f"battery {battery_id} is no longer available")
            capability = _conservation_control(sys_root, battery_path)
            if not capability["supported"]:
                raise RuntimeError(f"battery {battery_id} does not expose a writable conservation mode")
            control_path = Path(capability["path"])
            if capability["control"] == "charge_type":
                _write_sysfs_text(control_path, "Long_Life" if enabled else "Standard", undo)
            elif capability["control"] == "conservation_mode":
                _write_sysfs_text(control_path, "1" if enabled else "0", undo)
            else:
                raise RuntimeError(f"battery {battery_id} exposes an unsupported conservation control")

        return {
            "applied": True,
            "profile": settings.get("profile"),
            "battery_count": len(ranges),
            "conservation_count": len(conservation),
            "side_effects": True,
        }
    except Exception:
        _rollback(undo)
        if profile_changed and old_profile:
            _run(["powerprofilesctl", "set", old_profile], runner)
        raise


def enable_power_restore(
    target_system: bool = False,
    root: Path = Path("/"),
    runner=subprocess.run,
) -> None:
    """Enable persistent restoration on a running system or fresh target root."""
    root = Path(root)
    unit_candidates = (
        root / "usr/lib/systemd/system" / POWER_RESTORE_SERVICE,
        root / "etc/systemd/system" / POWER_RESTORE_SERVICE,
    )
    unit = next((path for path in unit_candidates if path.is_file()), None)
    if unit is None:
        raise RuntimeError(f"{POWER_RESTORE_SERVICE} is not installed; reinstall n0ct-setup")

    if target_system:
        wants = root / "etc/systemd/system/multi-user.target.wants"
        wants.mkdir(parents=True, exist_ok=True)
        link = wants / POWER_RESTORE_SERVICE
        link_target = os.path.relpath(unit, wants)
        if link.is_symlink():
            if os.readlink(link) == link_target:
                return
            link.unlink()
        elif link.exists():
            raise RuntimeError(f"refusing to replace existing non-symlink: {link}")
        link.symlink_to(link_target)
        return

    result = _run(["systemctl", "enable", POWER_RESTORE_SERVICE], runner, timeout=15)
    if result is None or result.returncode != 0:
        detail = (result.stderr or "").strip() if result else "systemctl unavailable"
        raise RuntimeError(f"could not enable persistent power settings: {detail}")
, (alias_result.stdout or "") if alias_result else "")
        name = alias_match.group(1) if alias_match else object_path.rsplit("/", 1)[-1].replace("_", ":")
        devices.append({
            "id": object_path,
            "name": name,
            "native_path": object_path,
            "kind": "accessory",
            "source": "bluez",
            "internal": False,
            "percentage": int(match.group(1)),
            "status": "unknown",
            "time_to_empty": "",
            "time_to_full": "",
            "energy_full": "",
            "energy_rate": "",
            "technology": "Bluetooth",
            "threshold_supported": False,
            "threshold_start": None,
            "threshold_end": None,
            "conservation_supported": False,
            "conservation_enabled": False,
            "conservation_control": "",
        })
    return devices


def _sysfs_attribute_writable(path: Path) -> bool:
    # Check the sysfs mode bits instead of os.access(): the installer usually
    # runs as root, and access(2) can report writable even for an interface
    # that the kernel deliberately publishes as read-only.
    try:
        return bool(path.stat().st_mode & 0o222)
    except OSError:
        return False


def _threshold_attributes(path: Path) -> tuple[str | None, str | None]:
    start = next((name for name in (
        "charge_control_start_threshold", "charge_start_threshold"
    ) if (path / name).is_file() and _sysfs_attribute_writable(path / name)), None)
    end = next((name for name in (
        "charge_control_end_threshold", "charge_stop_threshold"
    ) if (path / name).is_file() and _sysfs_attribute_writable(path / name)), None)
    return start, end


def _conservation_control(sys_root: Path, battery_path: Path) -> dict:
    # The generic power-supply ABI added charge_type/charge_types. Long_Life
    # is a firmware-defined conservation mode; it is not an arbitrary limit.
    available_types = _read(battery_path / "charge_types").replace("[", "").replace("]", "").split()
    if (
        "Long_Life" in available_types
        and "Standard" in available_types
        and (battery_path / "charge_type").is_file()
        and _sysfs_attribute_writable(battery_path / "charge_type")
    ):
        current_value = _read(battery_path / "charge_type")
        active = re.search(r"\[([^\]]+)\]", current_value)
        current = active.group(1) if active else current_value.split()[0] if current_value else ""
        return {
            "supported": True,
            "control": "charge_type",
            "enabled": current == "Long_Life",
            "path": str(battery_path / "charge_type"),
        }

    # Older ideapad_laptop kernels expose the conservation toggle on VPC2004.
    candidates = list((sys_root / "bus/platform/devices").glob("VPC2004:*/conservation_mode"))
    candidates.extend((sys_root / "bus/platform/drivers/ideapad_acpi").glob("VPC2004:*/conservation_mode"))
    for path in candidates:
        if not _sysfs_attribute_writable(path):
            continue
        current = _read(path)
        if current in ("0", "1"):
            return {
                "supported": True,
                "control": "conservation_mode",
                "enabled": current == "1",
                "path": str(path),
            }

    return {"supported": False, "control": "", "enabled": False, "path": ""}


def _sysfs_batteries(sys_root: Path) -> list[dict]:
    root = sys_root / "class" / "power_supply"
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    batteries = []
    for entry in entries:
        if _read(entry / "type").casefold() != "battery":
            continue
        start_attr, end_attr = _threshold_attributes(entry)
        start_value = _integer(entry / start_attr) if start_attr else None
        end_value = _integer(entry / end_attr) if end_attr else None
        threshold_supported = bool(start_attr and end_attr and start_value is not None and end_value is not None)
        conservation = _conservation_control(sys_root, entry)
        manufacturer, model = _read(entry / "manufacturer"), _read(entry / "model_name")
        name = " ".join(part for part in (manufacturer, model) if part).strip() or entry.name
        batteries.append({
            "id": entry.name,
            "name": name,
            "native_path": entry.name,
            "kind": "laptop" if entry.name.upper().startswith("BAT") else "battery",
            "source": "sysfs",
            "internal": _read(entry / "scope").casefold() == "system" or entry.name.upper().startswith("BAT"),
            "percentage": _integer(entry / "capacity"),
            "status": _read(entry / "status") or "unknown",
            "time_to_empty": "",
            "time_to_full": "",
            "energy_full": "",
            "energy_rate": "",
            "technology": _read(entry / "technology"),
            "threshold_supported": threshold_supported,
            "threshold_start": start_value,
            "threshold_end": end_value,
            "threshold_start_attribute": start_attr,
            "threshold_end_attribute": end_attr,
            "conservation_supported": conservation["supported"],
            "conservation_enabled": conservation["enabled"],
            "conservation_control": conservation["control"],
            "conservation_path": conservation["path"],
            "manufacturer": manufacturer,
            "model": model,
            "cycle_count": _integer(entry / "cycle_count"),
            "energy_now": _integer(entry / "energy_now"),
            "energy_full_uwh": _integer(entry / "energy_full"),
            "power_now": _integer(entry / "power_now"),
        })
    return batteries


def _cpu_inventory(sys_root: Path) -> dict:
    root = sys_root / "devices" / "system" / "cpu" / "cpufreq"
    policies = []
    governors, epp_values = set(), set()
    try:
        entries = sorted(root.glob("policy[0-9]*"), key=lambda item: item.name)
    except OSError:
        entries = []
    for entry in entries:
        available_governors = _read(entry / "scaling_available_governors").split()
        available_epp = _read(entry / "energy_performance_available_preferences").split()
        governors.update(available_governors)
        epp_values.update(available_epp)
        policies.append({
            "id": entry.name,
            "governor": _read(entry / "scaling_governor"),
            "available_governors": available_governors,
            "epp": _read(entry / "energy_performance_preference"),
            "available_epp": available_epp,
            "min_frequency": _integer(entry / "scaling_min_freq"),
            "max_frequency": _integer(entry / "scaling_max_freq"),
            "hardware_min_frequency": _integer(entry / "cpuinfo_min_freq"),
            "hardware_max_frequency": _integer(entry / "cpuinfo_max_freq"),
            "max_frequency_writable": (entry / "scaling_max_freq").exists(),
        })
    return {
        "policies": policies,
        "governors": sorted(governors),
        "epp_values": sorted(epp_values),
        "available": bool(policies),
    }


def _service_active(service: str, runner=subprocess.run) -> bool:
    result = _run(["systemctl", "is-active", "--quiet", service], runner, timeout=3)
    return bool(result and result.returncode == 0)


def _profile_capabilities(cpu: dict, runner=subprocess.run) -> dict:
    controller, current, profiles = "sysfs", "", []
    if shutil.which("powerprofilesctl"):
        result = _run(["powerprofilesctl", "get"], runner)
        listing = _run(["powerprofilesctl", "list"], runner)
        if result and result.returncode == 0:
            current = (result.stdout or "").strip()
            controller = "power-profiles-daemon"
            raw = (listing.stdout or "") if listing and listing.returncode == 0 else ""
            profiles = [
                profile for profile in PROFILE_IDS
                if re.search(rf"(?m)^\s*\*?\s*{re.escape(profile)}\s*:", raw)
                or profile == current
            ]
            if not profiles:
                profiles = [current] if current in PROFILE_IDS else []
    elif cpu["available"]:
        profiles = list(PROFILE_IDS)

    conflicts = []
    if _service_active("tlp.service", runner):
        conflicts.append("tlp")
    if _service_active("auto-cpufreq.service", runner):
        conflicts.append("auto-cpufreq")
    if conflicts:
        controller = "conflict"
    return {
        "controller": controller,
        "current_profile": current,
        "available_profiles": profiles,
        "profile_control_available": bool(profiles) and not conflicts,
        "conflicts": conflicts,
    }


def detect_power(sys_root: Path = SYSFS_ROOT, runner=subprocess.run) -> dict:
    """Return UPower peripherals plus sysfs battery/CPU data, without writes."""
    sys_root = Path(sys_root)
    sysfs_batteries = _sysfs_batteries(sys_root)
    upower_batteries = _upower_batteries(runner)
    by_native = {item["native_path"]: item for item in upower_batteries if item.get("native_path")}
    batteries, used_upower = [], set()
    for item in sysfs_batteries:
        upower_item = by_native.get(item["native_path"])
        merged = dict(upower_item or {})
        merged.update(item)
        if upower_item:
            merged["name"] = upower_item.get("name") or merged["name"]
            merged["percentage"] = upower_item.get("percentage")
            merged["percentage"] = item["percentage"] if merged["percentage"] is None else merged["percentage"]
            merged["status"] = upower_item.get("status") or merged["status"]
            used_upower.add(item["native_path"])
        batteries.append(merged)
    batteries.extend(item for item in upower_batteries
                     if not item.get("native_path") or item["native_path"] not in used_upower)
    batteries.sort(key=lambda item: (not item.get("internal", False), item["name"].casefold()))
    cpu = _cpu_inventory(sys_root)
    capabilities = _profile_capabilities(cpu, runner)
    return {
        "schema_version": 1,
        "batteries": batteries,
        "cpu": cpu,
        "profiles": capabilities["available_profiles"],
        "current_profile": capabilities["current_profile"],
        "controller": capabilities["controller"],
        "profile_control_available": capabilities["profile_control_available"],
        "conflicts": capabilities["conflicts"],
        "side_effects": False,
    }


def _write_sysfs_text(path: Path, value: str, undo: list[tuple[Path, str]]) -> None:
    previous = _read(path)
    if previous == "":
        raise RuntimeError(f"cannot read current value of {path.name}")
    path.write_text(f"{value}\n", encoding="ascii")
    undo.append((path, previous))


def _write_sysfs(path: Path, value: int, undo: list[tuple[Path, str]]) -> None:
    _write_sysfs_text(path, str(value), undo)


def _rollback(undo: list[tuple[Path, str]]) -> None:
    for path, value in reversed(undo):
        try:
            path.write_text(value + "\n", encoding="ascii")
        except OSError:
            pass


def _apply_cpu(settings: dict, cpu: dict, sys_root: Path, undo: list) -> None:
    if not cpu["available"]:
        raise RuntimeError("no CPU frequency policies were detected")
    governor = settings.get("governor")
    epp = settings.get("epp")
    max_percent = settings.get("max_performance", 100)
    if isinstance(max_percent, bool) or not isinstance(max_percent, int) or not 20 <= max_percent <= 100:
        raise ValueError("CPU maximum performance must be an integer from 20 to 100")
    for policy in cpu["policies"]:
        path = sys_root / "devices/system/cpu/cpufreq" / policy["id"]
        if governor:
            if governor not in policy["available_governors"]:
                raise ValueError(f"CPU governor {governor!r} is not available on {policy['id']}")
            _write_sysfs(path / "scaling_governor", governor, undo)
        if epp:
            if epp not in policy["available_epp"]:
                raise ValueError(f"CPU energy preference {epp!r} is not available on {policy['id']}")
            _write_sysfs(path / "energy_performance_preference", epp, undo)
        if max_percent < 100:
            maximum = policy["hardware_max_frequency"]
            minimum = policy["min_frequency"]
            maximum_path = path / "scaling_max_freq"
            if not maximum or not maximum_path.exists():
                raise RuntimeError(f"{policy['id']} does not expose a writable maximum frequency")
            _write_sysfs(maximum_path, max(minimum or 0, maximum * max_percent // 100), undo)


def apply_power_settings(settings: dict, sys_root: Path = SYSFS_ROOT, runner=subprocess.run) -> dict:
    """Apply CPU/profile and supported firmware battery thresholds transactionally."""
    if not isinstance(settings, dict):
        raise ValueError("power settings must be an object")
    sys_root = Path(sys_root)
    detected = detect_power(sys_root, runner)
    conflicts = detected["conflicts"]
    if conflicts:
        raise RuntimeError(
            "cannot change profiles while conflicting power controller(s) are active: "
            + ", ".join(conflicts)
        )

    undo: list[tuple[Path, str]] = []
    old_profile = detected["current_profile"]
    profile_changed = False
    try:
        profile = settings.get("profile")
        if profile is not None:
            if profile not in PROFILE_IDS or profile not in detected["profiles"]:
                raise ValueError(f"power profile {profile!r} is not supported on this system")
            if detected["controller"] == "power-profiles-daemon":
                result = _run(["powerprofilesctl", "set", profile], runner)
                if result is None or result.returncode != 0:
                    detail = (result.stderr or "").strip() if result else "powerprofilesctl unavailable"
                    raise RuntimeError(f"could not change power profile: {detail}")
                profile_changed = True
            elif detected["controller"] == "sysfs":
                preferences = {
                    "power-saver": ("powersave", "power"),
                    "balanced": ("schedutil", "balance_performance"),
                    "performance": ("performance", "performance"),
                }
                preferred_governor, preferred_epp = preferences[profile]
                cpu = detected["cpu"]
                governor = settings.get("governor") or (
                    preferred_governor if all(
                        preferred_governor in p["available_governors"] for p in cpu["policies"]
                    ) else None
                )
                epp = settings.get("epp") or (
                    preferred_epp if all(preferred_epp in p["available_epp"] for p in cpu["policies"])
                    else None
                )
                _apply_cpu(
                    {"governor": governor, "epp": epp, "max_performance": settings.get("max_performance", 100)},
                    cpu, sys_root, undo
                )
            else:
                raise RuntimeError("no supported power-profile controller is available")

        cpu_settings = settings.get("cpu", {})
        if cpu_settings:
            if detected["controller"] != "sysfs":
                raise RuntimeError("manual CPU controls are managed by power-profiles-daemon or another controller")
            _apply_cpu(cpu_settings, detected["cpu"], sys_root, undo)

        ranges = settings.get("battery_ranges", {})
        if not isinstance(ranges, dict):
            raise ValueError("battery_ranges must be an object")
        for battery_id, value in ranges.items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", battery_id) or not isinstance(value, dict):
                raise ValueError(f"invalid battery range entry for {battery_id!r}")
            start, end = value.get("start"), value.get("end")
            if (
                isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, int) or not isinstance(end, int)
                or not 0 <= start < end <= 100
            ):
                raise ValueError(f"battery range for {battery_id} must satisfy 0 <= start < end <= 100")
            battery_path = sys_root / "class/power_supply" / battery_id
            if not battery_path.exists() or _read(battery_path / "type").casefold() != "battery":
                raise ValueError(f"battery {battery_id} is no longer available")
            start_attr, end_attr = _threshold_attributes(battery_path)
            if not start_attr or not end_attr:
                raise RuntimeError(f"battery {battery_id} firmware does not expose both charge thresholds")
            _write_sysfs(battery_path / start_attr, start, undo)
            _write_sysfs(battery_path / end_attr, end, undo)

        conservation = settings.get("battery_conservation", {})
        if not isinstance(conservation, dict):
            raise ValueError("battery_conservation must be an object")
        for battery_id, enabled in conservation.items():
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", battery_id) or not isinstance(enabled, bool):
                raise ValueError(f"invalid conservation-mode entry for {battery_id!r}")
            battery_path = sys_root / "class/power_supply" / battery_id
            if not battery_path.exists() or _read(battery_path / "type").casefold() != "battery":
                raise ValueError(f"battery {battery_id} is no longer available")
            capability = _conservation_control(sys_root, battery_path)
            if not capability["supported"]:
                raise RuntimeError(f"battery {battery_id} does not expose a writable conservation mode")
            control_path = Path(capability["path"])
            if capability["control"] == "charge_type":
                _write_sysfs_text(control_path, "Long_Life" if enabled else "Standard", undo)
            elif capability["control"] == "conservation_mode":
                _write_sysfs_text(control_path, "1" if enabled else "0", undo)
            else:
                raise RuntimeError(f"battery {battery_id} exposes an unsupported conservation control")

        return {
            "applied": True,
            "profile": settings.get("profile"),
            "battery_count": len(ranges),
            "conservation_count": len(conservation),
            "side_effects": True,
        }
    except Exception:
        _rollback(undo)
        if profile_changed and old_profile:
            _run(["powerprofilesctl", "set", old_profile], runner)
        raise


def enable_power_restore(
    target_system: bool = False,
    root: Path = Path("/"),
    runner=subprocess.run,
) -> None:
    """Enable persistent restoration on a running system or fresh target root."""
    root = Path(root)
    unit_candidates = (
        root / "usr/lib/systemd/system" / POWER_RESTORE_SERVICE,
        root / "etc/systemd/system" / POWER_RESTORE_SERVICE,
    )
    unit = next((path for path in unit_candidates if path.is_file()), None)
    if unit is None:
        raise RuntimeError(f"{POWER_RESTORE_SERVICE} is not installed; reinstall n0ct-setup")

    if target_system:
        wants = root / "etc/systemd/system/multi-user.target.wants"
        wants.mkdir(parents=True, exist_ok=True)
        link = wants / POWER_RESTORE_SERVICE
        link_target = os.path.relpath(unit, wants)
        if link.is_symlink():
            if os.readlink(link) == link_target:
                return
            link.unlink()
        elif link.exists():
            raise RuntimeError(f"refusing to replace existing non-symlink: {link}")
        link.symlink_to(link_target)
        return

    result = _run(["systemctl", "enable", POWER_RESTORE_SERVICE], runner, timeout=15)
    if result is None or result.returncode != 0:
        detail = (result.stderr or "").strip() if result else "systemctl unavailable"
        raise RuntimeError(f"could not enable persistent power settings: {detail}")
