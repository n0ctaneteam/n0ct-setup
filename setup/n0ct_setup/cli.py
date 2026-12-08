"""Command-line interface for n0ct-setup."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .account_ops import available_shells, create_local_account, delete_local_account, update_local_account
from .catalog import export_catalog
from .engine import apply_template, build_plan
from .hardware import detect_hardware
from .drivers import apply_driver_choice, detect_driver_cards
from .kernels import detect_kernels, resolve_kernel_selection
from .locale_settings import (
    apply_locale_settings,
    reconcile_locale_settings,
    save_locale_settings,
)
from .inventory import (
    detect_installed_application_components,
    detect_installed_environment_components,
    detect_installed_session_components,
    reconcile_installed_application_components,
    reconcile_installed_environment_components,
    reconcile_installed_session_components,
)
from .power import apply_power_settings, detect_power
from .services import list_services, service_action, show_service
from .zram import detect_zram
from .xdg import reconcile_xdg_defaults
from .paths import SCHEMA_DIR
from .startup import run_startup
from .store import ConfigStore
from .users import list_accessible_accounts, resolve_user_context
from .validation import empty_preferences, load_json, validate_template

_MAX_PASSWORD_INPUT = 4096


def _schemas() -> dict:
    source_schemas = Path(__file__).resolve().parent.parent / "schemas"
    root = source_schemas if source_schemas.is_dir() else SCHEMA_DIR
    return {
        "system": root / "system.schema.json",
        "preferences": root / "preferences.schema.json",
        "template": root / "template.schema.json",
        "hardware": root / "hardware.schema.json",
        "kernels": root / "kernels.schema.json",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="n0ct-setup",
        description="N0ctOS configuration and deployment engine",
        epilog=(
            "Custom keybinding editing is not available in the CLI; "
            "use the N0ct Setup UI graphical configurator. A validated template "
            "created by that frontend can still be applied here."
        ),
    )
    parser.add_argument("--version", action="version", version=f"n0ct-setup {__version__}")
    parser.add_argument("--startup", action="store_true", help="reconcile system state and this desktop user's preferences")
    parser.add_argument("--dry-run", action="store_true", help="preview startup or apply operations")
    commands = parser.add_subparsers(dest="command")

    catalog = commands.add_parser("catalog", help="export the configuration catalog")
    catalog.add_argument("--json", action="store_true", required=True)

    schema = commands.add_parser("schema", help="export a JSON schema")
    schema.add_argument("kind", choices=("system", "preferences", "template", "hardware", "kernels"))
    schema.add_argument("--json", action="store_true", required=True)

    validate = commands.add_parser("validate", help="validate a configuration template")
    validate.add_argument("template", type=Path)
    validate.add_argument("--json", action="store_true")

    plan = commands.add_parser("plan", help="resolve a template without applying it")
    plan.add_argument("template", type=Path)
    plan.add_argument("--json", action="store_true")

    apply = commands.add_parser("apply", help="apply a validated configuration template")
    apply.add_argument("template", type=Path)
    apply.add_argument("--target-uid", type=int, help="transient target account UID for preferences; never stored")
    apply.add_argument(
        "--target-system",
        action="store_true",
        help="apply to a fresh-install target; defer hardware power writes until first boot",
    )
    apply.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="preview without applying")

    status = commands.add_parser("status", help="show stored N0ctOS configuration")
    status.add_argument("--json", action="store_true")
    status.add_argument("--target-uid", type=int, help="transient target account UID for preferences")

    accounts = commands.add_parser("accounts", help="list accounts accessible to the current caller")
    accounts.add_argument("--json", action="store_true", required=True)

    shells = commands.add_parser("shells", help="list supported interactive login shells")
    shells.add_argument("--json", action="store_true", required=True)

    update_user = commands.add_parser("user-update", help="update an account the caller may manage")
    update_user.add_argument("--uid", type=int, required=True)
    update_user.add_argument("--full-name")
    update_user.add_argument("--shell")
    admin_update = update_user.add_mutually_exclusive_group()
    admin_update.add_argument("--administrator", dest="administrator", action="store_const", const=True)
    admin_update.add_argument("--no-administrator", dest="administrator", action="store_const", const=False)
    update_user.add_argument("--password-stdin", action="store_true")
    update_user.add_argument("--json", action="store_true", required=True)

    delete_user = commands.add_parser("user-delete", help="remove an eligible local account")
    delete_user.add_argument("--uid", type=int, required=True)
    delete_user.add_argument("--json", action="store_true", required=True)

    create_user = commands.add_parser(
        "user-create",
        help="create a local user account (administrator only; password read from stdin)",
    )
    create_user.add_argument("--username", required=True)
    create_user.add_argument("--full-name", required=True)
    create_user.add_argument("--shell", required=True)
    create_user.add_argument("--administrator", action="store_true")
    create_user.add_argument("--json", action="store_true", required=True)

    detect = commands.add_parser("detect", help="inspect hardware or installed kernel state")
    detect.add_argument("kind", nargs="?", choices=("hardware", "kernels", "applications", "environments", "sessions", "power", "zram"), default="hardware")
    detect.add_argument("--mode", choices=("install", "modify"), default="modify",
                        help="interpret hardware/package state for a fresh target or the running system")
    detect.add_argument("--json", action="store_true", required=True)

    reconcile = commands.add_parser("reconcile", help="synchronize actual system and user state")
    reconcile.add_argument("kind", choices=("applications", "environments", "sessions", "xdg"))
    reconcile.add_argument("--target-uid", type=int, help="transient target account UID for XDG preferences")
    reconcile.add_argument("--json", action="store_true", required=True)

    kernel_plan = commands.add_parser("kernel-plan", help="resolve a kernel selection without changing packages")
    kernel_plan.add_argument("--mode", choices=("fresh", "modify"), required=True)
    kernel_plan.add_argument("--installed", action="append", help="known or custom installed kernel ID; may be repeated")
    kernel_plan.add_argument("--add", action="append", default=[], help="kernel profile to add; may be repeated")
    kernel_plan.add_argument("--remove", action="append", default=[], help="kernel profile to remove; may be repeated")
    kernel_plan.add_argument("--json", action="store_true", required=True)

    driver = commands.add_parser("driver", help="manage hardware-specific driver profiles")
    driver_commands = driver.add_subparsers(dest="driver_command", required=True)
    driver_set = driver_commands.add_parser("set", help="apply a compatible driver profile")
    driver_set.add_argument("card_id")
    driver_set.add_argument("profile_id")
    driver_set.add_argument("--json", action="store_true", required=True)

    locale = commands.add_parser("locale", help="read, persist or apply system locale and timezone")
    locale_commands = locale.add_subparsers(dest="locale_command", required=True)
    locale_save = locale_commands.add_parser("save", help="persist locale settings for a target system")
    locale_save.add_argument("--timezone", required=True)
    locale_save.add_argument("--values-json", required=True)
    locale_save.add_argument("--target-root", type=Path, default=Path("/"))
    locale_save.add_argument("--json", action="store_true", required=True)
    locale_apply = locale_commands.add_parser("apply", help="apply the saved or explicitly supplied locale and timezone")
    locale_apply.add_argument("--timezone")
    locale_apply.add_argument("--values-json")
    locale_apply.add_argument("--dry-run", action="store_true")
    locale_apply.add_argument("--json", action="store_true", required=True)
    locale_reconcile = locale_commands.add_parser(
        "reconcile",
        help="verify and repair deployed locale/timezone from authoritative system.json",
    )
    locale_reconcile.add_argument("--dry-run", action="store_true")
    locale_reconcile.add_argument("--json", action="store_true", required=True)

    power = commands.add_parser("power", help="apply or restore N0ctOS power settings")
    power_commands = power.add_subparsers(dest="power_command", required=True)
    power_commands.add_parser("restore", help="restore saved system CPU and battery settings")

    services = commands.add_parser("services", help="inspect and manage systemd services")
    service_commands = services.add_subparsers(dest="services_command", required=True)
    service_list = service_commands.add_parser("list", help="list installed services and runtime states")
    service_list.add_argument("--json", action="store_true", required=True)
    service_show = service_commands.add_parser("show", help="inspect a service in detail")
    service_show.add_argument("unit")
    service_show.add_argument("--json", action="store_true", required=True)
    service_control = service_commands.add_parser("action", help="perform an explicit service action")
    service_control.add_argument("unit")
    service_control.add_argument("action", choices=("enable", "disable", "start", "stop", "restart"))
    service_control.add_argument("--json", action="store_true", required=True)

    commands.add_parser("configure", help="show CLI configuration capabilities")
    return parser


def _emit(value, as_json: bool) -> None:
    if as_json:
        print(json.dumps(value, indent=2, sort_keys=True))
    else:
        print(value)


def _status(target_uid: int | None) -> dict:
    store = ConfigStore()
    system, system_exists = store.load_system()
    preferences = empty_preferences()
    preferences_exists = False
    try:
        context = resolve_user_context(target_uid)
        preferences, preferences_exists = store.load_preferences(context)
    except PermissionError:
        if target_uid is not None:
            raise
    return {
        "system_configured": system_exists,
        "system": system,
        "preferences_configured": preferences_exists,
        "preferences": preferences,
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.startup:
            if args.command:
                parser.error("--startup cannot be combined with another command")
            for result in run_startup(dry_run=args.dry_run):
                print(result)
            return 0
        if args.command == "catalog":
            _emit(export_catalog(), True)
            return 0
        if args.command == "schema":
            print(_schemas()[args.kind].read_text(encoding="utf-8"))
            return 0
        if args.command == "validate":
            validate_template(load_json(args.template))
            result = {"valid": True, "template": str(args.template)}
            _emit(result, args.json)
            if not args.json:
                print("Template is valid.")
            return 0
        if args.command == "plan":
            current_system = ConfigStore().load_system()[0]
            _emit(
                build_plan(load_json(args.template), installed=current_system["installed"]),
                args.json,
            )
            return 0
        if args.command == "apply":
            result = apply_template(
                load_json(args.template),
                target_uid=args.target_uid,
                dry_run=args.dry_run,
                target_system=args.target_system,
            )
            _emit(result, True)
            return 0
        if args.command == "detect":
            if args.kind == "hardware":
                result = detect_hardware()
                system, _ = ConfigStore().load_system()
                result["driver_cards"] = detect_driver_cards(
                    result,
                    system_config=system,
                    mode=args.mode,
                )
            elif args.kind == "kernels":
                result = detect_kernels()
            elif args.kind == "applications":
                result = detect_installed_application_components()
            elif args.kind == "environments":
                result = detect_installed_environment_components()
            elif args.kind == "sessions":
                result = detect_installed_session_components()
            elif args.kind == "power":
                result = detect_power()
            else:
                result = detect_zram()
            _emit(result, True)
            return 0
        if args.command == "reconcile":
            if args.kind == "xdg":
                _emit(reconcile_xdg_defaults(target_uid=args.target_uid), True)
                return 0
            if args.kind == "applications":
                _emit(reconcile_installed_application_components(), True)
                return 0
            if args.kind == "environments":
                _emit(reconcile_installed_environment_components(), True)
                return 0
            if args.kind == "sessions":
                _emit(reconcile_installed_session_components(), True)
                return 0
        if args.command == "kernel-plan":
            inventory = detect_kernels() if args.mode == "modify" else None
            installed = args.installed
            running_package = None
            if installed is None:
                installed = []
                if inventory is not None:
                    installed = [item["id"] for item in inventory["profiles"] if item["installed"]]
                    installed.extend(inventory["additional_installed_kernels"])
                    if inventory["running_package"] and inventory["running_package"] not in installed:
                        installed.append(inventory["running_package"])
                    running_package = inventory["running_package"]
            result = resolve_kernel_selection(
                installed=installed,
                add=args.add,
                remove=args.remove,
                mode=args.mode,
                running_package=running_package,
            )
            _emit(result, True)
            return 0
        if args.command == "accounts":
            result = list_accessible_accounts()
            result["available_shells"] = available_shells() if result["can_manage_others"] else []
            _emit(result, True)
            return 0
        if args.command == "shells":
            _emit({"shells": available_shells()}, True)
            return 0
        if args.command == "user-update":
            raw_password = None
            if args.password_stdin:
                raw_password = sys.stdin.read(_MAX_PASSWORD_INPUT + 1)
                if len(raw_password) > _MAX_PASSWORD_INPUT:
                    raise ValueError("password input is too long")
                if raw_password.endswith("\n"):
                    raw_password = raw_password[:-1]
            result = update_local_account(
                args.uid,
                full_name=args.full_name,
                shell=args.shell,
                password=raw_password,
                administrator=args.administrator,
            )
            _emit(result, True)
            return 0
        if args.command == "user-delete":
            _emit(delete_local_account(args.uid), True)
            return 0
        if args.command == "user-create":
            raw_password = sys.stdin.read(_MAX_PASSWORD_INPUT + 1)
            if len(raw_password) > _MAX_PASSWORD_INPUT:
                raise ValueError("password input is too long")
            if raw_password.endswith("\n"):
                raw_password = raw_password[:-1]
            result = create_local_account(
                args.username,
                args.full_name,
                args.shell,
                raw_password,
                administrator=args.administrator,
            )
            _emit(result, True)
            return 0
        if args.command == "services":
            if args.services_command == "list":
                _emit(list_services(), True)
                return 0
            if args.services_command == "show":
                _emit(show_service(args.unit), True)
                return 0
            if args.services_command == "action":
                _emit(service_action(args.unit, args.action), True)
                return 0
        if args.command == "driver":
            if args.driver_command == "set":
                _emit(
                    apply_driver_choice(args.card_id, args.profile_id),
                    args.json,
                )
                return 0
        if args.command == "locale":
            if args.locale_command == "save":
                values = json.loads(args.values_json)
                result = save_locale_settings(
                    values,
                    args.timezone,
                    target_root=args.target_root,
                )
                _emit(result, True)
                return 0

            if args.locale_command == "apply":
                if not args.values_json and not args.timezone:
                    result = reconcile_locale_settings(dry_run=args.dry_run)
                else:
                    if not args.values_json or not args.timezone:
                        raise ValueError("locale apply requires both --values-json and --timezone")
                    values = json.loads(args.values_json)
                    result = apply_locale_settings(
                        values,
                        args.timezone,
                        dry_run=args.dry_run,
                    )
                _emit(result, True)
                return 0

            if args.locale_command == "reconcile":
                result = reconcile_locale_settings(dry_run=args.dry_run)
                _emit(result, True)
                return 0
        if args.command == "power":
            if args.power_command == "restore":
                system, exists = ConfigStore().load_system()
                power_settings = system.get("settings", {}).get("power", {}) if exists else {}
                if not power_settings:
                    _emit({"restored": False, "reason": "no saved power settings"}, True)
                    return 0
                _emit(apply_power_settings(power_settings), True)
                return 0
        if args.command == "status":
            _emit(_status(args.target_uid), args.json)
            if not args.json:
                print("N0ctOS configuration loaded.")
            return 0
        if args.command == "configure":
            print("Guided CLI selectors are part of the next implementation phase.")
            print("Custom keybinding editing requires the N0ct Setup UI graphical configurator.")
            return 0
        parser.print_help()
        print("\nCustom keybinding editing requires the N0ct Setup UI graphical configurator.")
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"n0ct-setup: external operation failed with exit status {exc.returncode}", file=sys.stderr)
        return 1
    except (ValueError, PermissionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"n0ct-setup: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
