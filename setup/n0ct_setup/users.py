"""Transient account resolution.

Account identities are resolved from the OS at runtime and never serialized.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import pwd


@dataclass(frozen=True)
class UserContext:
    uid: int
    gid: int
    home: Path


def resolve_user_context(target_uid: int | None = None) -> UserContext:
    current_uid = os.getuid()
    current_euid = os.geteuid()
    uid = current_uid if target_uid is None else int(target_uid)
    if uid != current_uid and current_euid != 0:
        raise PermissionError("changing another account's preferences requires administrator privileges")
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
