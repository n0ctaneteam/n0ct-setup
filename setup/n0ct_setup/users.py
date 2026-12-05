"""Transient account resolution and caller authorization.

Account identities are resolved from the OS at runtime and never serialized.
When Calamares or the CLI is elevated, the original caller is recovered from
PKEXEC_UID/SUDO_UID so elevation alone does not grant cross-account access.
"""
from dataclasses import dataclass
from pathlib import Path
import grp
import os
import pwd


_ADMIN_GROUPS = ("wheel", "sudo")
_DISABLED_SHELLS = {"", "/bin/false", "/usr/bin/false", "/sbin/nologin", "/usr/sbin/nologin"}


@dataclass(frozen=True)
class UserContext:
    uid: int
    gid: int
    home: Path


def invoking_uid() -> int:
    """Return the desktop/CLI caller UID, not the elevated process UID."""
    if os.geteuid() != 0:
        return os.getuid()

    for variable in ("PKEXEC_UID", "SUDO_UID"):
        if variable not in os.environ:
            continue
        raw_uid = os.environ[variable]
        try:
            uid = int(raw_uid, 10)
        except (TypeError, ValueError) as exc:
            raise PermissionError(f"cannot validate the invoking account from {variable}") from exc
        if uid < 0:
            raise PermissionError(f"invalid invoking account UID in {variable}")
        return uid

    # A root process with no escalation marker is a direct root invocation.
    return 0


def require_administrator_caller() -> int:
    """Require root elevation and an administrator original caller."""
    caller_uid = invoking_uid()
    if os.geteuid() != 0 or not _is_administrator(caller_uid):
        raise PermissionError("account creation requires an administrator (wheel/sudo) account")
    return caller_uid


def _is_administrator(uid: int) -> bool:
    if uid == 0:
        return True

    try:
        account = pwd.getpwuid(uid)
        caller_groups = set(os.getgrouplist(account.pw_name, account.pw_gid))
    except (KeyError, OSError):
        return False

    for group_name in _ADMIN_GROUPS:
        try:
            admin_gid = grp.getgrnam(group_name).gr_gid
        except KeyError:
            continue
        if admin_gid in caller_groups:
            return True

    return False


def _minimum_user_uid(login_defs: Path = Path("/etc/login.defs")) -> int:
    """Use the local account policy; fail to the conventional 1000 boundary."""
    try:
        lines = login_defs.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 1000

    for line in lines:
        fields = line.partition("#")[0].split()
        if len(fields) >= 2 and fields[0] == "UID_MIN":
            try:
                return max(1, int(fields[1], 10))
            except ValueError:
                break
    return 1000


def _account_view(account, current_uid: int) -> dict:
    login = account.pw_name
    full_name = (getattr(account, "pw_gecos", "") or "").split(",", 1)[0].strip()
    admin_gids = set()
    for group_name in _ADMIN_GROUPS:
        try:
            admin_gids.add(grp.getgrnam(group_name).gr_gid)
        except KeyError:
            continue
    supplementary = set()
    try:
        supplementary = set(os.getgrouplist(login, account.pw_gid))
    except (KeyError, OSError):
        pass
    return {
        "uid": int(account.pw_uid),
        "username": login,
        "full_name": full_name or login,
        "shell": (getattr(account, "pw_shell", "") or ""),
        "is_administrator": bool(admin_gids.intersection(supplementary)),
        "is_current": int(account.pw_uid) == current_uid,
    }


def list_accessible_accounts() -> dict:
    """Return account rows the current caller may select in the UI.

    This is transient API output, not configuration state. Home paths,
    passwords, group lists and other unnecessary account data are omitted.
    """
    caller_uid = invoking_uid()
    can_manage_others = os.geteuid() == 0 and _is_administrator(caller_uid)

    if can_manage_others:
        uid_min = _minimum_user_uid()
        accounts = []
        for account in pwd.getpwall():
            uid = int(account.pw_uid)
            shell = (getattr(account, "pw_shell", "") or "").strip()
            if uid < uid_min or account.pw_name in {"root", "nobody"}:
                continue
            if not shell or shell in _DISABLED_SHELLS or Path(shell).name in {"nologin", "false"}:
                continue
            home = Path(account.pw_dir or "")
            if not home.is_absolute():
                continue
            accounts.append(_account_view(account, caller_uid))

        accounts.sort(key=lambda item: (not item["is_current"], item["username"].casefold()))
        return {"can_manage_others": True, "accounts": accounts}

    context = resolve_user_context(caller_uid)
    account = pwd.getpwuid(context.uid)
    return {
        "can_manage_others": False,
        "accounts": [_account_view(account, caller_uid)],
    }


def resolve_user_context(target_uid: int | None = None) -> UserContext:
    caller_uid = invoking_uid()
    uid = caller_uid if target_uid is None else int(target_uid)

    if uid < 0:
        raise ValueError("target UID must be a non-negative integer")

    if uid != caller_uid:
        if os.geteuid() != 0 or not _is_administrator(caller_uid):
            raise PermissionError(
                "only an administrator (wheel/sudo group) may change another account's preferences"
            )

    if uid == 0:
        raise PermissionError("root does not have an N0ctOS desktop-preferences context")

    try:
        account = pwd.getpwuid(uid)
    except KeyError as exc:
        raise ValueError(f"the operating system has no account with UID {uid}") from exc

    home = Path(account.pw_dir)
    if not home.is_absolute():
        raise ValueError("the selected account has no absolute home directory")

    return UserContext(uid=account.pw_uid, gid=account.pw_gid, home=home)


def current_user_context() -> UserContext:
    if os.geteuid() == 0:
        raise PermissionError(
            "this operation must run as the logged-in desktop user; do not run --startup through sudo"
        )
    return resolve_user_context(os.getuid())
