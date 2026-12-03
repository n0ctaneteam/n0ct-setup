"""Administrator-only local-account creation.

Credentials are accepted through stdin by the CLI, then passed to chpasswd
through its stdin pipe. They are never written to config, temporary files,
environment variables, or command arguments.
"""
from pathlib import Path
import os
import pwd
import re
import shutil
import subprocess

from .users import require_administrator_caller


_USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
_MAX_FULL_NAME_LENGTH = 128
_MAX_PASSWORD_LENGTH = 4096


def available_shells(shells_file: Path = Path("/etc/shells")) -> list[dict]:
    """Return executable interactive shells explicitly allowed by /etc/shells."""
    try:
        lines = Path(shells_file).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    result = []
    seen = set()
    for line in lines:
        shell = line.partition("#")[0].strip()
        if not shell or not shell.startswith("/"):
            continue

        path = Path(shell)
        if not path.is_file() or not os.access(path, os.X_OK):
            continue
        if path.name in {"nologin", "false"}:
            continue

        canonical = str(path.resolve())
        if canonical in seen:
            continue
        seen.add(canonical)
        result.append({"path": shell, "name": path.name})

    result.sort(key=lambda item: (
        item["name"] not in {"bash", "zsh", "fish"},
        item["name"],
        item["path"],
    ))
    return result


def _check_result(result, operation: str) -> None:
    if result.returncode == 0:
        return
    detail = (result.stderr or result.stdout or "").strip()
    raise RuntimeError(detail or f"{operation} failed with exit status {result.returncode}")


def create_local_account(
    username: str,
    full_name: str,
    shell: str,
    password: str,
    administrator: bool = False,
    runner=subprocess.run,
    shells_file: Path = Path("/etc/shells"),
) -> dict:
    """Create a local account and set its password without persisting secrets."""
    require_administrator_caller()

    if not isinstance(username, str) or not _USERNAME_RE.fullmatch(username):
        raise ValueError("username must start with a lowercase letter or underscore and contain only lowercase letters, digits, hyphens or underscores")

    if username in {"root", "nobody"}:
        raise ValueError("that username is reserved")

    if not isinstance(full_name, str):
        raise ValueError("full name must be text")
    full_name = full_name.strip()
    if (
        not full_name
        or len(full_name) > _MAX_FULL_NAME_LENGTH
        or ":" in full_name
        or any(ord(char) < 32 or ord(char) == 127 for char in full_name)
    ):
        raise ValueError("full name must contain 1 to 128 printable characters and cannot contain a colon")

    if not isinstance(password, str) or not 8 <= len(password) <= _MAX_PASSWORD_LENGTH:
        raise ValueError("password must contain between 8 and 4096 characters")
    if any(char in password for char in (":", "\n", "\r", "\0")):
        raise ValueError("password cannot contain a colon or line break")

    allowed_shells = {item["path"] for item in available_shells(shells_file)}
    if shell not in allowed_shells:
        raise ValueError("selected shell is not an executable login shell listed in /etc/shells")

    try:
        pwd.getpwnam(username)
    except KeyError:
        pass
    else:
        raise ValueError(f"an account named {username} already exists")

    extra_groups = []
    if administrator:
        import grp
        try:
            grp.getgrnam("wheel")
        except KeyError as exc:
            raise RuntimeError("the wheel administrator group does not exist on this system") from exc
        extra_groups = ["--groups", "wheel"]

    useradd = shutil.which("useradd")
    chpasswd = shutil.which("chpasswd")
    userdel = shutil.which("userdel")
    if not useradd or not chpasswd or not userdel:
        raise FileNotFoundError("useradd, chpasswd and userdel must be installed")

    created = runner(
        [
            useradd,
            "--create-home",
            "--user-group",
            "--shell", shell,
            "--comment", full_name,
            *extra_groups,
            username,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    _check_result(created, "useradd")

    try:
        password_result = runner(
            [chpasswd],
            input=f"{username}:{password}\n",
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        _check_result(password_result, "chpasswd")
    except Exception as exc:
        cleanup = runner(
            [userdel, "--remove", username],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if cleanup.returncode != 0:
            cleanup_detail = (cleanup.stderr or cleanup.stdout or "").strip()
            raise RuntimeError(
                "password setup failed and account cleanup also failed: "
                f"{cleanup_detail or cleanup.returncode}"
            ) from exc
        raise RuntimeError(
            "password setup failed; the newly created account was removed"
        ) from exc

    try:
        account = pwd.getpwnam(username)
    except KeyError as exc:
        cleanup = runner(
            [userdel, "--remove", username],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        detail = (cleanup.stderr or cleanup.stdout or "").strip()
        raise RuntimeError(
            "account creation completed but the account database cannot find it; "
            f"cleanup status: {detail or cleanup.returncode}"
        ) from exc

    return {
        "created": True,
        "uid": int(account.pw_uid),
        "username": account.pw_name,
        "administrator": bool(administrator),
    }
