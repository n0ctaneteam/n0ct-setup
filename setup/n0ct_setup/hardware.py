"""Read-only hardware inventory and recommendation profiles."""
from pathlib import Path
import os
import platform
import shlex
import subprocess


PCI_VENDOR_NAMES = {
    "0x8086": "Intel",
    "0x1002": "AMD",
    "0x10de": "NVIDIA",
    "0x15ad": "VMware",
    "0x1af4": "Virtio",
    "0x1234": "QEMU/Bochs",
    "0x80ee": "VirtualBox",
}
DISPLAY_CLASS = "0x03"
NETWORK_CLASS = "0x02"
AUDIO_CLASS = "0x04"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _cpu_info(proc_root: Path) -> dict:
    cpuinfo = _read(proc_root / "cpuinfo")
    fields = {}
    if cpuinfo:
        first_processor = cpuinfo.split("\n\n", 1)[0]
        for line in first_processor.splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()

    vendor_id = fields.get("vendor_id", "")
    brand = fields.get("model name", fields.get("Hardware", "Unknown CPU"))
    microcode_package = None
    if vendor_id == "GenuineIntel":
        microcode_package = "intel-ucode"
    elif vendor_id == "AuthenticAMD":
        microcode_package = "amd-ucode"

    return {
        "architecture": platform.machine() or "unknown",
        "brand": brand,
        "vendor_id": vendor_id or None,
        "family": fields.get("cpu family"),
        "model": fields.get("model"),
        "stepping": fields.get("stepping"),
        "microcode": fields.get("microcode"),
        "logical_cores": os.cpu_count(),
        "confidence": "high" if vendor_id else "low",
        "microcode_recommendation": {
            "package": microcode_package,
            "confidence": "high" if microcode_package else "unknown",
        },
    }


def _pci_product_names(runner=subprocess.run) -> dict[str, str]:
    """Read human-readable PCI product names when pciutils is available."""
    try:
        result = runner(
            ["lspci", "-mm", "-nn"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    if result.returncode != 0:
        return {}

    names = {}
    for line in (result.stdout or "").splitlines():
        try:
            fields = shlex.split(line)
        except ValueError:
            continue
        if len(fields) >= 4:
            names[fields[0]] = fields[3]
    return names


def _pci_devices(sys_root: Path, product_names: dict[str, str] | None = None) -> list[dict]:
    devices_root = sys_root / "bus/pci/devices"
    try:
        entries = sorted(devices_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []

    product_names = product_names or {}
    devices = []
    for entry in entries:
        vendor_id = _read(entry / "vendor").lower()
        device_id = _read(entry / "device").lower()
        class_code = _read(entry / "class").lower()
        if not class_code.startswith(("0x03", "0x02", "0x04")):
            continue

        if class_code.startswith(DISPLAY_CLASS):
            device_type = "display"
        elif class_code.startswith(NETWORK_CLASS):
            device_type = "network"
        elif class_code.startswith(AUDIO_CLASS):
            device_type = "audio"
        else:
            device_type = "other"

        driver_path = entry / "driver"
        try:
            driver = driver_path.resolve(strict=True).name
        except OSError:
            driver = None

        interfaces = []
        if device_type == "network":
            interface_root = entry / "net"
            try:
                interfaces = sorted(item.name for item in interface_root.iterdir())
            except OSError:
                pass
        is_wireless = any(
            (Path(sys_root) / "class/net" / name / "wireless").exists()
            for name in interfaces
        )
        devices.append({
            "address": entry.name,
            "type": device_type,
            "kind": (
                "Wi-Fi adapter" if device_type == "network" and is_wireless
                else "Ethernet adapter" if device_type == "network"
                else "Audio controller" if device_type == "audio"
                else "Graphics adapter" if device_type == "display"
                else device_type
            ),
            "vendor_id": vendor_id or None,
            "vendor": PCI_VENDOR_NAMES.get(vendor_id, "Unknown"),
            "product": product_names.get(
                entry.name,
                f"PCI device {device_id[2:]}" if device_id else "Unknown device",
            ),
            "device_id": device_id or None,
            "class_code": class_code or None,
            "driver": driver,
            "interfaces": interfaces,
            "confidence": "high" if vendor_id and device_id and class_code else "partial",
        })
    return devices


def _graphics_recommendations(devices: list[dict]) -> list[dict]:
    recommendations = []
    for device in devices:
        if device["type"] != "display":
            continue

        vendor_id = device["vendor_id"]
        if vendor_id == "0x8086":
            profile = "intel-graphics"
            manual_review = False
            reason = "Intel display hardware detected; use the Mesa and Intel Vulkan stack"
        elif vendor_id == "0x1002":
            profile = "amd-graphics"
            manual_review = False
            reason = "AMD display hardware detected; use the Mesa and Radeon Vulkan stack"
        elif vendor_id == "0x10de":
            profile = "nvidia-graphics"
            manual_review = True
            reason = "NVIDIA hardware detected; select a driver compatible with this GPU generation and kernel"
        elif vendor_id in {"0x15ad", "0x1af4", "0x1234", "0x80ee"}:
            profile = "virtual-graphics"
            manual_review = False
            reason = "Virtual display hardware detected; use the matching virtual graphics stack"
        else:
            profile = "generic-graphics"
            manual_review = True
            reason = "Display vendor is not mapped to a supported automatic profile"

        recommendations.append({
            "device_address": device["address"],
            "profile": profile,
            "confidence": device["confidence"],
            "manual_review_required": manual_review,
            "reason": reason,
        })
    return recommendations


def _virtualization(runner=subprocess.run) -> dict:
    try:
        result = runner(
            ["systemd-detect-virt", "--vm"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return {"type": "unknown", "confidence": "unknown"}

    detected = (result.stdout or "").strip()
    if result.returncode == 0 and detected and detected != "none":
        return {"type": detected, "confidence": "high"}
    if result.returncode == 1:
        return {"type": "none", "confidence": "high"}
    return {"type": "unknown", "confidence": "unknown"}


def _display_connectors(sys_root: Path) -> list[dict]:
    """Return connected DRM display outputs without requiring a desktop session."""
    connector_root = Path(sys_root) / "class/drm"
    try:
        entries = sorted(connector_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []

    connectors = []
    for entry in entries:
        if "-" not in entry.name or not entry.name.startswith("card"):
            continue
        status = _read(entry / "status")
        if status != "connected":
            continue
        connector_name = entry.name.split("-", 1)[1]
        connectors.append({
            "id": entry.name,
            "name": connector_name,
            "status": status,
            "product": f"Connected display · {connector_name}",
        })
    return connectors


def _bluetooth_devices(sys_root: Path) -> list[dict]:
    """Return detected Bluetooth HCI controllers and their bound kernel driver."""
    bluetooth_root = Path(sys_root) / "class/bluetooth"
    try:
        entries = sorted(bluetooth_root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []

    devices = []
    for entry in entries:
        if not entry.name.startswith("hci"):
            continue
        driver = None
        try:
            driver = entry.resolve(strict=True).parent.joinpath("driver").resolve(strict=True).name
        except OSError:
            pass
        devices.append({
            "id": entry.name,
            "name": _read(entry / "name") or "Bluetooth controller",
            "address": _read(entry / "address"),
            "driver": driver,
            "status": "Running" if driver else "Detected",
        })
    return devices


def detect_hardware(
    sys_root: Path = Path("/sys"),
    proc_root: Path = Path("/proc"),
    runner=subprocess.run,
) -> dict:
    """Return a read-only inventory; never loads modules or installs packages."""
    devices = _pci_devices(Path(sys_root), _pci_product_names(runner))
    display_devices = [item for item in devices if item["type"] == "display"]
    gpu_vendors = sorted({item["vendor_id"] for item in display_devices if item["vendor_id"]})

    return {
        "schema_version": 1,
        "cpu": _cpu_info(Path(proc_root)),
        "pci_devices": devices,
        "displays": _display_connectors(Path(sys_root)),
        "bluetooth": _bluetooth_devices(Path(sys_root)),
        "graphics": {
            "devices": display_devices,
            "hybrid_graphics": len(display_devices) > 1,
            "recommendations": _graphics_recommendations(display_devices),
        },
        "virtualization": _virtualization(runner),
        "summary": {
            "display_adapter_count": len(display_devices),
            "display_vendor_ids": gpu_vendors,
            "network_adapter_count": sum(item["type"] == "network" for item in devices),
            "audio_controller_count": sum(item["type"] == "audio" for item in devices),
        },
        "side_effects": False,
    }
