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
