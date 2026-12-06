"""Systemd display-manager selection helpers."""
import os
import subprocess
import uuid
from pathlib import Path


_GREETER_UNITS = {
    "sddm": "sddm.service",
    "gdm": "gdm.service",
    "greetd": "greetd.service",
}


def set_default_greeter(
    greeter: str | None,
    *,
    system_root: Path = Path("/"),
    target_system: bool = False,
    runner=subprocess.run,
) -> bool:
    """Set or clear display-manager.service without starting a greeter.

    The operation only changes the systemd alias. It never starts, stops, or
    restarts a display manager, so applying settings cannot log the user out.
    """
    if greeter not in (None, "", *_GREETER_UNITS):
        raise ValueError(f"unsupported default greeter: {greeter!r}")

    root = Path(system_root)
    alias = root / "etc/systemd/system/display-manager.service"
    alias.parent.mkdir(parents=True, exist_ok=True)

    previous_target = None
    if alias.is_symlink():
        previous_target = alias.readlink()
    elif alias.exists():
        raise RuntimeError(
            f"{alias} exists and is not a symlink; refusing to replace it"
        )

    if greeter:
        unit = _GREETER_UNITS[greeter]
        relative_unit = Path("usr/lib/systemd/system") / unit
        unit_path = root / relative_unit
        if not unit_path.exists():
            relative_unit = Path("etc/systemd/system") / unit
            unit_path = root / relative_unit
        if not unit_path.exists():
            raise RuntimeError(
                f"cannot set {greeter} as the default greeter: {unit} is not installed"
            )
        target = "/" + relative_unit.as_posix()
        if previous_target is not None and previous_target.as_posix() == target:
            return False
    else:
        if previous_target is None:
            return False
        target = None

    temporary = alias.with_name(f".{alias.name}.{uuid.uuid4().hex}.tmp")
    try:
        if target is None:
            alias.unlink()
        else:
            temporary.symlink_to(target)
            os.replace(temporary, alias)

        if not target_system:
            result = runner(
                ["systemctl", "daemon-reload"],
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if result.returncode != 0:
                if previous_target is None:
                    alias.unlink(missing_ok=True)
                else:
                    rollback = alias.with_name(
                        f".{alias.name}.{uuid.uuid4().hex}.rollback"
                    )
                    rollback.symlink_to(previous_target)
                    os.replace(rollback, alias)
                detail = (result.stderr or result.stdout or "").strip()
                raise RuntimeError(
                    "systemd could not reload the updated display-manager alias"
                    + (f": {detail}" if detail else "")
                )
    finally:
        temporary.unlink(missing_ok=True)

    return True
