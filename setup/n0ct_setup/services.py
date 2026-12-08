"""Systemd service inventory and guarded service controls for the setup UI."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Any

_SERVICE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@-]*\.service$")
_ACTIONS = frozenset({"enable", "disable", "start", "stop", "restart"})
_LIST_TIMEOUT = 45
_ACTION_TIMEOUT = 90

_SHOW_PROPERTIES = (
    "Id", "Names", "Description", "LoadState", "ActiveState", "SubState",
    "UnitFileState", "FragmentPath", "SourcePath", "DropInPaths", "MainPID",
    "ExecMainPID", "ExecMainCode", "ExecMainStatus", "ExecStart", "ExecStartPre",
    "ExecStartPost", "ExecStop", "ExecStopPost", "User", "Group",
    "DynamicUser", "WorkingDirectory", "RootDirectory", "Environment",
    "After", "Before", "Wants", "Requires", "Requisite", "BindsTo", "PartOf",
    "ConsistsOf", "Conflicts", "ConflictedBy", "Triggers", "TriggeredBy",
    "PropagatesReloadTo", "ReloadPropagatedFrom", "JoinsNamespaceOf",
    "CanStart", "CanStop", "CanReload", "NeedDaemonReload", "Result",
    "Restart", "RestartUSec", "TimeoutStartUSec", "TimeoutStopUSec",
    "MemoryCurrent", "TasksCurrent", "CPUUsageNSec", "InvocationID",
)


def _systemctl(arguments: list[str], *, timeout: int = _LIST_TIMEOUT) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("systemctl")
    if not executable:
        raise RuntimeError("systemctl is not installed; this service manager is unsupported.")
    try:
        result = subprocess.run(
            [executable, *arguments],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("systemctl timed out while inspecting services.") from exc
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        raise RuntimeError(message or f"systemctl exited with status {result.returncode}.")
    return result


def _parse_properties(output: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in output.splitlines():
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        key, separator, value = line.partition("=")
        if separator:
            if key == "Id" and "Id" in current:
                records.append(current)
                current = {}
            current[key] = value
    if current:
        records.append(current)
    return records


def _service_row(properties: dict[str, str], file_state: str = "unknown") -> dict[str, Any]:
    unit = properties.get("Id") or properties.get("Names", "").split(" ", 1)[0]
    active = properties.get("ActiveState", "unknown")
    sub = properties.get("SubState", "unknown")
    description = properties.get("Description", "")
    return {
        "unit": unit,
        "name": description if description and description != unit else unit,
        "description": description,
        "load_state": properties.get("LoadState", "unknown"),
        "active_state": active,
        "sub_state": sub,
        "unit_file_state": properties.get("UnitFileState", file_state),
        "fragment_path": properties.get("FragmentPath", ""),
        "drop_in_paths": properties.get("DropInPaths", ""),
        "main_pid": properties.get("MainPID", "0"),
        "result": properties.get("Result", ""),
        "is_running": active == "active" and sub not in {"exited", "dead"},
        "is_failed": active == "failed",
        "is_template": "@" in unit and unit.endswith("@.service"),
    }


def _validate_unit(unit: str) -> str:
    value = unit.strip()
    if not _SERVICE_NAME.fullmatch(value):
        raise ValueError("Invalid service unit name.")
    return value


def list_services() -> dict[str, Any]:
    """Return installed service unit files and every currently loaded service."""
    file_result = _systemctl([
        "list-unit-files", "--type=service", "--all", "--no-legend", "--no-pager",
    ])
    file_states: dict[str, str] = {}
    for line in file_result.stdout.splitlines():
        columns = line.split()
        if len(columns) >= 2 and columns[0].endswith(".service"):
            file_states[columns[0]] = columns[1]

    # Unit files alone omit runtime-generated and transient service instances.
    # Merge the live manager inventory so active transient units are discoverable.
    loaded_result = _systemctl([
        "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain",
    ])
    loaded_units: set[str] = set()
    for line in loaded_result.stdout.splitlines():
        columns = line.split(None, 4)
        if columns and columns[0].endswith(".service"):
            loaded_units.add(columns[0])

    units = sorted(set(file_states) | loaded_units)
    if not units:
        return {"manager": "systemd", "services": [], "count": 0}

    properties = _systemctl(["show", "--all", "--no-pager", *units]).stdout
    by_unit: dict[str, dict[str, str]] = {}
    for item in _parse_properties(properties):
        # Index aliases as well as the canonical Id so the inventory does not
        # lose a listed unit name when systemd resolves it to another unit.
        names = set(item.get("Names", "").split())
        if item.get("Id"):
            names.add(item["Id"])
        for name in names:
            if name.endswith(".service"):
                by_unit.setdefault(name, item)

    rows = []
    for unit in units:
        item = by_unit.get(unit, {"Id": unit, "Description": unit})
        file_state = file_states.get(unit, "unknown")
        item.setdefault("UnitFileState", file_state)
        rows.append(_service_row(item, file_state))

    rows.sort(key=lambda item: (str(item["name"]).casefold(), str(item["unit"]).casefold()))
    return {"manager": "systemd", "services": rows, "count": len(rows)}


def show_service(unit: str) -> dict[str, Any]:
    """Return full systemd properties, source unit files and recent journal output."""
    unit = _validate_unit(unit)
    properties_output = _systemctl(["show", "--all", "--no-pager", unit]).stdout
    parsed = _parse_properties(properties_output)
    if not parsed or parsed[0].get("LoadState") == "not-found":
        raise RuntimeError(f"Service unit {unit} was not found.")
    properties = parsed[0]

    try:
        unit_file = _systemctl(["cat", "--no-pager", unit]).stdout
    except RuntimeError:
        unit_file = "No readable installed unit file (the unit may be generated or transient)."

    journal_executable = shutil.which("journalctl")
    if journal_executable:
        try:
            journal_result = subprocess.run(
                [journal_executable, "-u", unit, "-n", "60", "--no-pager", "-o", "short-iso"],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            journal = journal_result.stdout.strip()
            if journal_result.returncode != 0 and not journal:
                journal = (journal_result.stderr or "Journal output is unavailable.").strip()
        except subprocess.SubprocessError as exc:
            journal = f"Journal output is unavailable: {exc}"
    else:
        journal = "journalctl is not installed."

    return {
        **_service_row(properties),
        "properties": properties,
        "unit_file": unit_file,
        "journal": journal,
    }


def service_action(unit: str, action: str) -> dict[str, Any]:
    """Perform an explicit system service action; mutations require root."""
    unit = _validate_unit(unit)
    if action not in _ACTIONS:
        raise ValueError(f"Unsupported service action: {action}")
    if os.geteuid() != 0:
        raise PermissionError("Administrator privileges are required to change system services.")

    _systemctl([action, unit], timeout=_ACTION_TIMEOUT)
    return {
        "action": action,
        "unit": unit,
        "service": show_service(unit),
    }
