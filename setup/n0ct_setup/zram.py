"""ZRAM inventory and systemd-zram-generator configuration helpers."""
from __future__ import annotations

import configparser
import gzip
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DEFAULT_ZRAM_SETTINGS = {
    "preset": "recommended",
    "size_mode": "auto",
    "size_percent": 50,
    "size_mib": 4096,
    "compression_algorithm": "auto",
    "swap_priority": 100,
}

PRESETS = {"recommended", "low_cpu", "more_compression", "custom"}
ALGORITHMS = {"auto", "lz4", "zstd", "lzo", "lzo-rle"}


def _read(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def normalize_zram_settings(settings: dict | None) -> dict:
    if settings is None:
        settings = {}
    if not isinstance(settings, dict):
        raise ValueError("ZRAM settings must be an object")
    allowed = set(DEFAULT_ZRAM_SETTINGS)
    unknown = set(settings) - allowed - {"_apply_now"}
    if unknown:
        raise ValueError("unsupported ZRAM setting(s): " + ", ".join(sorted(unknown)))

    result = dict(DEFAULT_ZRAM_SETTINGS)
    result.update({key: value for key, value in settings.items() if key != "_apply_now"})
    if "preset" not in settings:
        result["preset"] = "recommended"
    if result["preset"] not in PRESETS:
        raise ValueError("ZRAM preset must be recommended, low_cpu, more_compression or custom")
    if result["size_mode"] not in {"auto", "percent", "fixed"}:
        raise ValueError("ZRAM size_mode must be auto, percent or fixed")
    if isinstance(result["size_percent"], bool) or not isinstance(result["size_percent"], int) or not 10 <= result["size_percent"] <= 100:
        raise ValueError("ZRAM size_percent must be an integer from 10 to 100")
    if isinstance(result["size_mib"], bool) or not isinstance(result["size_mib"], int) or not 256 <= result["size_mib"] <= 65536:
        raise ValueError("ZRAM size_mib must be an integer from 256 to 65536")
    if result["compression_algorithm"] not in ALGORITHMS:
        raise ValueError("unsupported ZRAM compression algorithm")
    if isinstance(result["swap_priority"], bool) or not isinstance(result["swap_priority"], int) or not -1 <= result["swap_priority"] <= 32767:
        raise ValueError("ZRAM swap_priority must be an integer from -1 to 32767")

    # Presets are authoritative. Custom is the only preset that permits the
    # size and algorithm controls to diverge from the built-in combinations.
    if result["preset"] == "recommended":
        result.update(size_mode="auto", size_percent=50, size_mib=4096, compression_algorithm="auto")
    elif result["preset"] == "low_cpu":
        result.update(size_mode="auto", size_percent=50, size_mib=4096, compression_algorithm="lz4")
    elif result["preset"] == "more_compression":
        result.update(size_mode="auto", size_percent=50, size_mib=4096, compression_algorithm="zstd")
    return result


def _size_expression(settings: dict) -> str:
    mode = settings["size_mode"]
    if mode == "auto":
        return "min(ram / 2, 4096)"
    if mode == "percent":
        return f"ram * {settings['size_percent']} / 100"
    return f"{settings['size_mib']}M"


def render_zram_generator_config(settings: dict) -> str:
    values = normalize_zram_settings(settings)
    lines = [
        "# Managed by N0ctOS Setup. Edit through the Memory & Swap page.",
        "[zram0]",
        f"zram-size = {_size_expression(values)}",
    ]
    algorithm = values["compression_algorithm"]
    if algorithm != "auto":
        lines.append(f"compression-algorithm = {algorithm}")
    lines.append(f"swap-priority = {values['swap_priority']}")
    return "\n".join(lines) + "\n"


def _parse_config(path: Path) -> dict:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        with path.open(encoding="utf-8") as stream:
            parser.read_file(stream)
    except (OSError, configparser.Error):
        return {}
    if not parser.has_section("zram0"):
        return {}
    section = parser["zram0"]
    size = section.get("zram-size", "").strip()
    algorithm = section.get("compression-algorithm", "auto").strip()
    priority_text = section.get("swap-priority", "100").strip()
    settings = dict(DEFAULT_ZRAM_SETTINGS)
    settings["compression_algorithm"] = algorithm if algorithm in ALGORITHMS else "auto"
    try:
        settings["swap_priority"] = int(priority_text)
    except ValueError:
        pass
    if not size or size == "min(ram / 2, 4096)":
        settings["size_mode"] = "auto"
    else:
        percent = re.fullmatch(r"ram\s*\*\s*(\d+)\s*/\s*100", size)
        fixed = re.fullmatch(r"(\d+)\s*(?:M|MiB)?", size, re.IGNORECASE)
        if percent:
            settings["size_mode"] = "percent"
            settings["size_percent"] = int(percent.group(1))
        elif fixed:
            settings["size_mode"] = "fixed"
            settings["size_mib"] = int(fixed.group(1))
    if settings["size_mode"] != "auto":
        # A hand-tuned capacity is a Custom configuration, even when it uses
        # one of the named preset algorithms. Do not let preset normalisation
        # discard the size selected by an existing generator configuration.
        settings["preset"] = "custom"
    elif settings["compression_algorithm"] == "lz4":
        settings["preset"] = "low_cpu"
    elif settings["compression_algorithm"] == "zstd":
        settings["preset"] = "more_compression"
    elif settings["compression_algorithm"] == "auto":
        settings["preset"] = "recommended"
    else:
        settings["preset"] = "custom"
    try:
        return normalize_zram_settings(settings)
    except ValueError:
        return dict(DEFAULT_ZRAM_SETTINGS)


def _parse_swaps(path: Path) -> list[dict]:
    content = _read(path)
    lines = content.splitlines()
    swaps = []
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 5:
            continue
        try:
            size_kib, used_kib, priority = map(int, fields[2:5])
        except ValueError:
            continue
        swaps.append({
            "path": fields[0],
            "type": fields[1],
            "size_mib": round(size_kib / 1024, 1),
            "used_mib": round(used_kib / 1024, 1),
            "priority": priority,
            "zram": fields[0].startswith("/dev/zram"),
        })
    return swaps


def _kernel_config_algorithms(root: Path) -> list[str]:
    """Read explicit ZRAM backend support from the running kernel config.

    Per-device comp_algorithm remains authoritative when a ZRAM device exists.
    This fallback is useful on a fresh installer where no /dev/zram0 has been
    created yet, and deliberately returns no guessed algorithms if the config
    cannot be inspected.
    """
    root = Path(root)
    release = _read(root / "proc/sys/kernel/osrelease", os.uname().release)
    candidates = [
        root / "proc/config.gz",
        root / "boot" / f"config-{release}",
        root / "usr/lib/modules" / release / "build/.config",
        root / "usr/lib/modules" / release / "config",
    ]
    config_text = ""
    for candidate in candidates:
        try:
            if candidate.name.endswith(".gz"):
                with gzip.open(candidate, "rt", encoding="utf-8", errors="replace") as stream:
                    config_text = stream.read()
            else:
                config_text = candidate.read_text(encoding="utf-8", errors="replace")
        except (OSError, EOFError):
            continue
        if config_text:
            break
    if not config_text:
        return []

    settings = {}
    for line in config_text.splitlines():
        if line.startswith("CONFIG_") and "=" in line:
            key, value = line.split("=", 1)
            settings[key] = value.strip().strip('"')

    algorithms = []
    if settings.get("CONFIG_ZRAM_BACKEND_LZ4") == "y":
        algorithms.append("lz4")
    if settings.get("CONFIG_ZRAM_BACKEND_ZSTD") == "y":
        algorithms.append("zstd")
    if settings.get("CONFIG_ZRAM_BACKEND_LZO") == "y":
        algorithms.extend(("lzo", "lzo-rle"))
    return algorithms


def detect_zram(root: Path = Path("/"), runner=subprocess.run) -> dict:
    """Inspect ZRAM devices, swap devices and zram-generator without writes."""
    root = Path(root)
    sys_root = root / "sys"
    proc_root = root / "proc"
    swaps = _parse_swaps(proc_root / "swaps")
    active_zram = {item["path"] for item in swaps if item["zram"]}
    devices = []
    supported_algorithms: list[str] = []
    block_root = sys_root / "block"
    try:
        entries = sorted(block_root.glob("zram[0-9]*"), key=lambda item: item.name)
    except OSError:
        entries = []
    for entry in entries:
        stat = _read(entry / "mm_stat").split()
        original = compressed = resident = 0
        if len(stat) >= 3:
            try:
                original, compressed, resident = map(int, stat[:3])
            except ValueError:
                pass
        disk_bytes = 0
        try:
            disk_bytes = int(_read(entry / "disksize", "0"))
        except ValueError:
            pass
        raw_algorithm = _read(entry / "comp_algorithm")
        for candidate in re.sub(r"[\[\]]", "", raw_algorithm).split():
            if candidate not in supported_algorithms:
                supported_algorithms.append(candidate)
        selected = re.search(r"\[([^\]]+)\]", raw_algorithm)
        algorithm = selected.group(1) if selected else (raw_algorithm.split()[0] if raw_algorithm else "unknown")
        device = f"/dev/{entry.name}"
        devices.append({
            "id": entry.name,
            "path": device,
            "active_swap": device in active_zram,
            "capacity_mib": round(disk_bytes / (1024 * 1024), 1),
            "original_mib": round(original / (1024 * 1024), 1),
            "compressed_mib": round(compressed / (1024 * 1024), 1),
            "physical_mib": round(resident / (1024 * 1024), 1),
            "saved_mib": round((original - resident) / (1024 * 1024), 1),
            "compression_ratio": round(original / compressed, 2) if compressed > 0 else 0.0,
            "algorithm": algorithm,
            "mm_stat_available": len(stat) >= 3,
        })

    package_installed = False
    try:
        result = runner(
            ["pacman", "-Qq", "zram-generator"],
            check=False, capture_output=True, text=True, timeout=5,
        )
        package_installed = result.returncode == 0 and "zram-generator" in (result.stdout or "").split()
    except (OSError, subprocess.SubprocessError, AttributeError):
        pass
    generator = root / "usr/lib/systemd/system-generators/zram-generator"
    package_installed = package_installed or generator.exists()

    managed_config_path = root / "etc/systemd/zram-generator.conf.d/90-n0ctos.conf"
    base_config_path = root / "etc/systemd/zram-generator.conf"
    config_path = managed_config_path if managed_config_path.is_file() else base_config_path
    config_exists = config_path.is_file()
    if not supported_algorithms:
        supported_algorithms = _kernel_config_algorithms(root)
    settings = _parse_config(config_path) if config_exists else dict(DEFAULT_ZRAM_SETTINGS)
    zswap = _read(sys_root / "module/zswap/parameters/enabled", "N").casefold() in {"y", "yes", "1"}
    swappiness_text = _read(proc_root / "sys/vm/swappiness")
    try:
        swappiness = int(swappiness_text)
    except ValueError:
        swappiness = None
    power_states = _read(sys_root / "power/state").split()
    return {
        "available": True,
        "package_installed": package_installed,
        "configured": config_exists,
        "settings": settings,
        "devices": devices,
        "supported_algorithms": supported_algorithms,
        "swap_devices": swaps,
        "active_zram": bool(active_zram),
        "zswap_enabled": zswap,
        "swappiness": swappiness,
        "hibernation_supported": "disk" in power_states,
        "side_effects": False,
    }


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def apply_zram_settings(
    settings: dict | None,
    *,
    enabled: bool,
    apply_now: bool = False,
    root: Path = Path("/"),
    runner=subprocess.run,
) -> dict:
    """Persist generator configuration and make only safe runtime attempts.

    A running ZRAM swap device is never swapped off, reset or restarted. In
    that case the new persistent configuration is kept for the next boot.
    """
    root = Path(root)
    values = normalize_zram_settings(settings)
    config_path = root / "etc/systemd/zram-generator.conf.d/90-n0ctos.conf"
    inventory = detect_zram(root=root, runner=runner)
    if enabled:
        _atomic_write(config_path, render_zram_generator_config(values))
    else:
        config_path.unlink(missing_ok=True)

    if not apply_now:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": "Configuration saved for the next boot.",
        }

    if inventory["active_zram"]:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": "A ZRAM device is currently holding swap data. It was left untouched; the new configuration takes effect after reboot.",
        }

    if enabled and inventory["devices"]:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": "A ZRAM block device already exists. It was left untouched; the new configuration takes effect after reboot.",
        }

    if not enabled:
        # Do not stop a unit while it is still backed by an active swap entry.
        # When /proc/swaps is clear, stop the generated unit only if systemd
        # reports it active, then reload the generator configuration.
        try:
            active = runner(
                ["systemctl", "is-active", "--quiet", "dev-zram0.swap"],
                check=False, capture_output=True, text=True, timeout=15,
            )
            if active.returncode == 0:
                stopped = runner(
                    ["systemctl", "stop", "dev-zram0.swap"],
                    check=False, capture_output=True, text=True, timeout=30,
                )
                if stopped.returncode != 0:
                    return {
                        "configured": True,
                        "runtime_applied": False,
                        "reboot_required": True,
                        "reason": (stopped.stderr or "systemd could not stop the inactive ZRAM swap unit").strip(),
                    }
            result = runner(
                ["systemctl", "daemon-reload"],
                check=False, capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as error:
            return {
                "configured": True,
                "runtime_applied": False,
                "reboot_required": True,
                "reason": str(error),
            }
        if result.returncode != 0:
            return {
                "configured": True,
                "runtime_applied": False,
                "reboot_required": True,
                "reason": (result.stderr or "systemd could not reload generators").strip(),
            }
        return {
            "configured": True,
            "runtime_applied": True,
            "reboot_required": False,
            "reason": "ZRAM was disabled without interrupting active swap data.",
        }

    try:
        reload_result = runner(
            ["systemctl", "daemon-reload"],
            check=False, capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": str(error),
        }
    if reload_result.returncode != 0:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": (reload_result.stderr or "systemd could not reload generators").strip(),
        }
    try:
        start_result = runner(
            ["systemctl", "start", "dev-zram0.swap"],
            check=False, capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": str(error),
        }
    if start_result.returncode != 0:
        return {
            "configured": True,
            "runtime_applied": False,
            "reboot_required": True,
            "reason": (start_result.stderr or "systemd could not start dev-zram0.swap").strip(),
        }
    return {
        "configured": True,
        "runtime_applied": True,
        "reboot_required": False,
        "reason": "The ZRAM swap device was started successfully.",
    }
