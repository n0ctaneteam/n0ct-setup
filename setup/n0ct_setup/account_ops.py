"""Administrator-only local-account creation.

Credentials are accepted through stdin by the CLI, then passed to chpasswd
through its stdin pipe. They are never written to config, temporary files,
environment variables, or command arguments.
"""
from pathlib import Path
import grp
import os
import pwd
import re
import shutil
import subprocess

from .users import invoking_uid, require_administrator_caller, resolve_user_context


_USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
_MAX_FULL_NAME_LENGTH = 128
_MAX_PASSWORD_LENGTH = 4096
_DEFAULT_GROUPS = (
    ("users", True, True),
    ("lp", False, False),
    ("video", False, False),
    ("network", False, False),
    ("storage", False, False),
    ("wheel", False, True),
    ("audio", False, False),
    ("nopasswdlogin", False, True),
)
_DEFAULT_SUPPLEMENTARY_GROUPS = ("users", "lp", "video", "network", "storage", "audio")
_ADMIN_SUDOERS_PATH = Path("/etc/sudoers.d/10-n0ctos-admins")
_ADMIN_SUDOERS_CONTENT = "%wheel ALL=(ALL) ALL\n"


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




def _ensure_default_groups(runner=subprocess.run) -> None:
    """Create the stock Calamares account groups that are optional on disk."""
    for name, must_exist, system_group in _DEFAULT_GROUPS:
        try:
            grp.getgrnam(name)
            continue
        except KeyError:
            if must_exist:
                raise RuntimeError(f"required system group {name} is missing")

        groupadd = shutil.which("groupadd")
        if not groupadd:
            raise FileNotFoundError("groupadd must be installed to prepare default account groups")

        command = [groupadd]
        if system_group:
            command.append("--system")
        command.append(name)
        result = runner(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            # Do not fail on a concurrent group creation; otherwise surface
            # the same failure Calamares' SetupGroupsJob would report.
            try:
                grp.getgrnam(name)
            except KeyError:
                _check_result(result, f"groupadd ({name})")


def _ensure_admin_sudoers(path: Path = _ADMIN_SUDOERS_PATH) -> None:
    """Ensure the wheel group has a root-owned, read-only sudo policy file."""
    path = Path(path)
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)

    if path.is_symlink():
        raise PermissionError("refusing to replace a symbolic link in sudoers.d")

    if path.exists():
        current = path.read_text(encoding="utf-8", errors="replace")
        if current != _ADMIN_SUDOERS_CONTENT:
            raise RuntimeError(f"{path} already exists with different sudo policy")
        os.chown(path, 0, 0)
        os.chmod(path, 0o440)
        return

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o440)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(_ADMIN_SUDOERS_CONTENT)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o440)
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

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

    _ensure_default_groups(runner)
    supplementary_groups = list(_DEFAULT_SUPPLEMENTARY_GROUPS)
    if administrator:
        supplementary_groups.append("wheel")

    extra_groups = ["--groups", ",".join(sorted(set(supplementary_groups)))] if supplementary_groups else []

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
        account = pwd.getpwnam(username)
        home_directory = Path(getattr(account, "pw_dir", "") or f"/home/{username}")
        os.chmod(home_directory, 0o700)

        password_result = runner(
            [chpasswd],
            input=f"{username}:{password}\n",
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        _check_result(password_result, "chpasswd")

        if administrator:
            _ensure_admin_sudoers()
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
                "account setup failed and account cleanup also failed: "
                f"{cleanup_detail or cleanup.returncode}"
            ) from exc
        raise RuntimeError(
            "account setup failed; the newly created account was removed"
        ) from exc

    return {
        "created": True,
        "uid": int(account.pw_uid),
        "username": account.pw_name,
        "administrator": bool(administrator),
    }



def _is_account_administrator(username: str, primary_gid: int) -> bool:
    """Return whether an account belongs to wheel or sudo."""
    for name in ("wheel", "sudo"):
        try:
            group = grp.getgrnam(name)
        except KeyError:
            continue
        if group.gr_gid == primary_gid or username in group.gr_mem:
            return True
    return False


def update_local_account(
    uid: int,
    full_name: str | None = None,
    shell: str | None = None,
    password: str | None = None,
    administrator: bool | None = None,
    runner=subprocess.run,
    shells_file: Path = Path("/etc/shells"),
) -> dict:
    """Update one authorized account without exposing passwords in argv or files."""
    if os.geteuid() != 0:
        raise PermissionError("account changes require administrator elevation")

    # resolve_user_context permits self-service edits but rejects an ordinary
    # user attempting to target another UID.
    resolve_user_context(uid)
    account = pwd.getpwuid(uid)
    if account.pw_uid == 0 or account.pw_name in {"root", "nobody"}:
        raise PermissionError("the system administrator account cannot be edited here")

    normalized_name = None
    if full_name is not None:
        if not isinstance(full_name, str):
            raise ValueError("full name must be text")
        normalized_name = full_name.strip()
        if (
            not normalized_name
            or len(normalized_name) > _MAX_FULL_NAME_LENGTH
            or ":" in normalized_name
            or any(ord(char) < 32 or ord(char) == 127 for char in normalized_name)
        ):
            raise ValueError("full name must contain 1 to 128 printable characters and cannot contain a colon")

    if shell is not None:
        if shell not in {item["path"] for item in available_shells(shells_file)}:
            raise ValueError("selected shell is not an executable login shell listed in /etc/shells")

    if password is not None:
        if not isinstance(password, str) or not 8 <= len(password) <= _MAX_PASSWORD_LENGTH:
            raise ValueError("password must contain between 8 and 4096 characters")
        if any(char in password for char in (":", "\n", "\r", "\0")):
            raise ValueError("password cannot contain a colon or line break")

    if administrator is not None:
        require_administrator_caller()
        if administrator:
            _ensure_admin_sudoers()

    if normalized_name is None and shell is None and password is None and administrator is None:
        raise ValueError("no account changes were requested")

    usermod = shutil.which("usermod")
    if normalized_name is not None or shell is not None or administrator is not None:
        if not usermod:
            raise FileNotFoundError("usermod must be installed")

        command = [usermod]
        if normalized_name is not None:
            command.extend(["--comment", normalized_name])
        if shell is not None:
            command.extend(["--shell", shell])

        if administrator is not None:
            supplementary = []
            for group in grp.getgrall():
                if account.pw_name in group.gr_mem and group.gr_gid != account.pw_gid:
                    if not administrator and group.gr_name in {"wheel", "sudo"}:
                        continue
                    supplementary.append(group.gr_name)

            if administrator and "wheel" not in supplementary:
                try:
                    grp.getgrnam("wheel")
                except KeyError as exc:
                    raise RuntimeError("the wheel administrator group does not exist on this system") from exc
                supplementary.append("wheel")

            command.extend(["--groups", ",".join(sorted(set(supplementary)))])
        command.append(account.pw_name)

        changed = runner(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        _check_result(changed, "usermod")

    if password is not None:
        chpasswd = shutil.which("chpasswd")
        if not chpasswd:
            raise FileNotFoundError("chpasswd must be installed")
        changed_password = runner(
            [chpasswd],
            input=f"{account.pw_name}:{password}\n",
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        _check_result(changed_password, "chpasswd")

    updated = pwd.getpwnam(account.pw_name)
    return {
        "updated": True,
        "uid": int(updated.pw_uid),
        "username": updated.pw_name,
        "full_name": (getattr(updated, "pw_gecos", "") or "").split(",", 1)[0].strip() or updated.pw_name,
        "shell": updated.pw_shell,
        "administrator": _is_account_administrator(updated.pw_name, updated.pw_gid),
    }


def delete_local_account(
    uid: int,
    runner=subprocess.run,
) -> dict:
    """Remove an eligible non-current local account and its home directory."""
    require_administrator_caller()
    if os.geteuid() != 0:
        raise PermissionError("account removal requires administrator elevation")

    caller_uid = invoking_uid()
    if int(uid) == caller_uid:
        raise PermissionError("the currently logged-in account cannot be removed")

    minimum_uid = 1000
    try:
        for line in Path("/etc/login.defs").read_text(encoding="utf-8", errors="replace").splitlines():
            fields = line.partition("#")[0].split()
            if len(fields) >= 2 and fields[0] == "UID_MIN":
                minimum_uid = max(1, int(fields[1], 10))
                break
    except OSError:
        pass

    account = pwd.getpwuid(int(uid))
    if account.pw_uid < minimum_uid or account.pw_name in {"root", "nobody"}:
        raise PermissionError("system accounts cannot be removed from this page")

    userdel = shutil.which("userdel")
    if not userdel:
        raise FileNotFoundError("userdel must be installed")

    result = runner(
        [userdel, "--remove", account.pw_name],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    _check_result(result, "userdel")
    return {"deleted": True, "uid": int(uid), "username": account.pw_name}
