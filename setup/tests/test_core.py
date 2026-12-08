import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from n0ct_setup.account_ops import _ensure_admin_sudoers, _ensure_default_groups, available_shells, create_local_account, delete_local_account, update_local_account
from n0ct_setup.catalog import export_catalog
from n0ct_setup.engine import apply_template
from n0ct_setup.resolver import resolve_selections
from n0ct_setup.startup import run_startup
from n0ct_setup.hardware import detect_hardware
from n0ct_setup.inventory import (
    detect_installed_session_components,
    reconcile_installed_environment_components,
    reconcile_installed_session_components,
)
from n0ct_setup.sessions import set_default_greeter
from n0ct_setup.kernels import detect_kernels, resolve_kernel_selection
from n0ct_setup.paths import preferences_path
from n0ct_setup.patches import packages_from_add_patches
from n0ct_setup.store import ConfigStore
from n0ct_setup.users import UserContext, list_accessible_accounts, require_administrator_caller, resolve_user_context
PATCH_ROOT = Path(__file__).resolve().parents[1] / "patches"


from n0ct_setup.validation import (
    empty_preferences,
    empty_system_config,
    validate_preferences,
    validate_system_config,
    validate_template,
)
from n0ct_setup.xdg import apply_xdg_defaults


class EnvironmentModelNotificationTests(unittest.TestCase):
    @staticmethod
    def _function_body(source, signature, next_signature):
        start = source.index(signature)
        end = source.index(next_signature, start)
        return source[start:end]

    def test_async_catalogue_load_notifies_environment_qml_model(self):
        root = Path(__file__).resolve().parents[2]
        source = (root / "src/modules/n0ctossettings/N0ctOSSettingsViewStep.cpp").read_text(
            encoding="utf-8"
        )
        body = self._function_body(
            source,
            "N0ctOSSettingsViewStep::loadCatalog(const QJsonObject& catalog)",
            "N0ctOSSettingsViewStep::loadInstalledState(const QJsonObject& status)",
        )
        self.assertIn("emit settingsChanged();", body)

    def test_persisted_selections_notify_environment_qml_model(self):
        root = Path(__file__).resolve().parents[2]
        source = (root / "src/modules/n0ctossettings/N0ctOSSettingsViewStep.cpp").read_text(
            encoding="utf-8"
        )
        body = self._function_body(
            source,
            "N0ctOSSettingsViewStep::loadInstalledState(const QJsonObject& status)",
            "N0ctOSSettingsViewStep::loadHardware(const QJsonObject& hardware)",
        )
        self.assertIn("emit settingsChanged();", body)

class CatalogTests(unittest.TestCase):
    def test_catalog_has_fixed_core_stack(self):
        catalog = export_catalog()
        self.assertEqual(catalog["core"]["audio"]["provider"], "pipewire")
        self.assertEqual(catalog["core"]["bluetooth"]["provider"], "bluez")
        self.assertEqual(catalog["core"]["network"]["default"], "NetworkManager")

    def test_advanced_domains_and_kernel_default(self):
        catalog = export_catalog()
        self.assertTrue(catalog["domains"]["hardware"]["advanced"])
        self.assertTrue(catalog["domains"]["kernels"]["advanced"])
        self.assertEqual(catalog["domains"]["kernels"]["default"], ["linux-zen"])
        self.assertTrue(catalog["domains"]["keybindings"]["frontend_required"])

    def test_excluded_domains_are_not_present(self):
        domains = export_catalog()["domains"]
        for excluded in ("skins", "accessibility", "dotfiles"):
            self.assertNotIn(excluded, domains)


class SessionCatalogAndServiceTests(unittest.TestCase):
    def test_catalog_contains_only_the_requested_starter_session_choices(self):
        domains = export_catalog()["domains"]
        self.assertEqual(list(domains["window_managers"]["options"]), ["hyprland"])
        self.assertEqual(set(domains["desktop_environments"]["options"]), {"gnome", "cosmic"})
        self.assertEqual(set(domains["greeters"]["options"]), {"sddm", "gdm", "greetd"})
        self.assertNotIn("packages", domains["greeters"]["options"]["greetd"])
        self.assertEqual(
            packages_from_add_patches(
                domains["greeters"]["options"]["greetd"]["patches"]["add"],
                patches_dir=PATCH_ROOT,
            ),
            ["greetd", "greetd-tuigreet"],
        )

    def test_detects_installed_sessions_and_default_greeter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            unit_dir = root / "usr/lib/systemd/system"
            unit_dir.mkdir(parents=True)
            (unit_dir / "sddm.service").write_text("[Unit]\\n")
            alias = root / "etc/systemd/system/display-manager.service"
            alias.parent.mkdir(parents=True)
            alias.symlink_to("/usr/lib/systemd/system/sddm.service")

            packages = [
                "hyprland",
                "gnome-shell",
                "gnome-session",
                "gnome-settings-daemon",
                "gnome-control-center",
                "nautilus",
                "gnome-keyring",
                "sddm",
            ]
            runner = lambda *args, **kwargs: SimpleNamespace(
                returncode=0, stdout=chr(10).join(packages) + chr(10), stderr=""
            )
            detected = detect_installed_session_components(
                runner=runner,
                system_root=root,
                patches_dir=PATCH_ROOT,
            )

        self.assertTrue(detected["available"])
        self.assertEqual(detected["components"]["window_managers"], ["hyprland"])
        self.assertEqual(detected["components"]["desktop_environments"], ["gnome"])
        self.assertEqual(detected["components"]["greeters"], ["sddm"])
        self.assertEqual(detected["default_greeter"], "sddm")

    def test_dangling_display_manager_alias_is_not_a_default_greeter(self):
        from n0ct_setup.inventory import detect_installed_session_components

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            patch_root = root / "patches"
            patch_root.mkdir()
            (patch_root / "gdm.add.yaml").write_text(
                "packages:\\n  add:\\n    - gdm\\n", encoding="utf-8"
            )
            alias = root / "etc/systemd/system/display-manager.service"
            alias.parent.mkdir(parents=True)
            alias.symlink_to("/usr/lib/systemd/system/gdm.service")
            catalog = {
                "domains": {
                    "window_managers": {"options": {}},
                    "desktop_environments": {"options": {}},
                    "greeters": {
                        "options": {
                            "gdm": {"patches": {"add": ["gdm.add.yaml"]}},
                        },
                    },
                },
            }
            runner = lambda command, **kwargs: SimpleNamespace(
                returncode=0, stdout="gdm\\n", stderr=""
            )

            result = detect_installed_session_components(
                catalog=catalog,
                runner=runner,
                system_root=root,
                patches_dir=patch_root,
            )

        self.assertTrue(result["available"])
        self.assertEqual(result["components"]["greeters"], ["gdm"])
        self.assertIsNone(result["default_greeter"])

    def test_default_greeter_updates_alias_without_starting_display_manager(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            units = root / "usr/lib/systemd/system"
            units.mkdir(parents=True)
            (units / "gdm.service").write_text("[Unit]\\n")
            runner = unittest.mock.Mock(
                return_value=SimpleNamespace(returncode=0, stdout="", stderr="")
            )

            changed = set_default_greeter("gdm", system_root=root, runner=runner)
            alias = root / "etc/systemd/system/display-manager.service"

            self.assertTrue(changed)
            self.assertEqual(alias.readlink().as_posix(), "/usr/lib/systemd/system/gdm.service")
            runner.assert_called_once()
            self.assertEqual(runner.call_args.args[0], ["systemctl", "daemon-reload"])

            set_default_greeter("", system_root=root, runner=runner)
            self.assertFalse(alias.is_symlink())
            self.assertEqual(runner.call_count, 2)

    def test_reconcile_clears_stale_default_when_display_manager_alias_is_missing(self):
        class Store:
            def __init__(self):
                self.value = empty_system_config()
                self.value["installed"]["greeters"] = ["sddm"]
                self.value["settings"]["sessions"] = {"default_greeter": "sddm"}

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        store = Store()
        runner = lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout="sddm\n", stderr=""
        )
        with patch("n0ct_setup.inventory.require_administrator_caller"):
            result = reconcile_installed_session_components(
                store=store,
                runner=runner,
                system_root=Path(tempfile.mkdtemp()),
            )

        self.assertTrue(result["available"])
        self.assertEqual(store.value["settings"]["sessions"]["default_greeter"], "")

    def test_default_greeter_rejects_missing_unit(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, "is not installed"):
                set_default_greeter("sddm", system_root=Path(temporary), target_system=True)

    def test_default_greeter_rejects_unknown_id(self):
        with self.assertRaisesRegex(ValueError, "unsupported default greeter"):
            set_default_greeter("lightdm", target_system=True)


class ValidationTests(unittest.TestCase):
    def test_empty_system_configuration_is_valid(self):
        self.assertEqual(validate_system_config(empty_system_config())["schema_version"], 1)

    def test_empty_preferences_are_valid(self):
        self.assertEqual(validate_preferences(empty_preferences())["xdg_defaults"], {})

    def test_system_config_validates_global_xdg_defaults(self):
        value = empty_system_config()
        value["settings"]["xdg_defaults"] = {
            "text/html": "browser.desktop",
            "x-scheme-handler/https": "browser.desktop",
        }
        self.assertEqual(validate_system_config(value)["settings"]["xdg_defaults"]["text/html"], "browser.desktop")

    def test_system_config_rejects_null_global_xdg_defaults(self):
        value = empty_system_config()
        value["settings"]["xdg_defaults"] = {"text/html": None}
        with self.assertRaisesRegex(ValueError, "invalid XDG desktop entry"):
            validate_system_config(value)

    def test_rejects_account_identity_in_preferences(self):
        value = empty_preferences()
        value["username"] = "must-not-be-persisted"
        with self.assertRaisesRegex(ValueError, "identity field"):
            validate_preferences(value)

    def test_rejects_nested_identity_in_template(self):
        value = {
            "schema_version": 1,
            "system": {"settings": {"home": "/home/example"}},
            "preferences": {},
        }
        with self.assertRaisesRegex(ValueError, "identity field"):
            validate_template(value)

    def test_rejects_home_path_even_when_nested_under_an_unrelated_key(self):
        value = empty_system_config()
        value["settings"]["cache_path"] = "/home/someone/.cache"
        with self.assertRaisesRegex(ValueError, "home/runtime paths"):
            validate_system_config(value)

    def test_accepts_zram_configuration_and_transient_apply_flag(self):
        value = {
            "schema_version": 1,
            "system": {
                "add": {"zram": ["enabled"]},
                "settings": {
                    "zram": {
                        "preset": "recommended",
                        "size_mode": "auto",
                        "size_percent": 50,
                        "size_mib": 4096,
                        "compression_algorithm": "auto",
                        "swap_priority": 100,
                        "_apply_now": True,
                    },
                },
            },
            "preferences": {},
        }
        original = dict(value["system"]["settings"]["zram"])
        validate_template(value)
        self.assertEqual(value["system"]["settings"]["zram"], original)

    def test_rejects_invalid_zram_preset(self):
        value = {
            "schema_version": 1,
            "system": {"settings": {"zram": {"preset": "turbo"}}},
            "preferences": {},
        }
        with self.assertRaisesRegex(ValueError, "preset"):
            validate_template(value)

    def test_saved_zram_settings_reject_transient_apply_flag(self):
        value = empty_system_config()
        value["settings"]["zram"] = {
            "preset": "recommended",
            "_apply_now": True,
        }
        with self.assertRaisesRegex(ValueError, "transient _apply_now"):
            validate_system_config(value)

    def test_accepts_sessions_and_default_greeter_configuration(self):
        value = {
            "schema_version": 1,
            "system": {
                "add": {
                    "window_managers": ["hyprland"],
                    "desktop_environments": ["gnome"],
                    "greeters": ["greetd"],
                },
                "settings": {"sessions": {"default_greeter": "greetd"}},
            },
            "preferences": {},
        }
        self.assertEqual(validate_template(value)["system"]["settings"]["sessions"]["default_greeter"], "greetd")

    def test_rejects_unknown_default_greeter(self):
        value = empty_system_config()
        value["settings"]["sessions"] = {"default_greeter": "lightdm"}
        with self.assertRaisesRegex(ValueError, "default_greeter"):
            validate_system_config(value)

    def test_rejects_unknown_domain_selection(self):
        value = {
            "schema_version": 1,
            "system": {"add": {"sessions": ["not-in-catalog"]}},
            "preferences": {},
        }
        with self.assertRaisesRegex(ValueError, "unknown sessions"):
            validate_template(value)


class HardwareDetectionTests(unittest.TestCase):
    def test_detects_cpu_microcode_and_intel_graphics_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sys_root = root / "sys"
            proc_root = root / "proc"
            pci = sys_root / "bus/pci/devices/0000:00:02.0"
            pci.mkdir(parents=True)
            (pci / "vendor").write_text("0x8086\n")
            (pci / "device").write_text("0x9a49\n")
            (pci / "class").write_text("0x030000\n")
            driver = sys_root / "bus/pci/drivers/i915"
            driver.mkdir(parents=True)
            (pci / "driver").symlink_to(driver)
            proc_root.mkdir()
            (proc_root / "cpuinfo").write_text(
                "processor : 0\n"
                "vendor_id : GenuineIntel\n"
                "model name : Test Intel CPU\n"
                "cpu family : 6\n"
                "model : 140\n"
                "stepping : 1\n"
            )

            def no_virtualization(command, **kwargs):
                class Result:
                    returncode = 1
                    stdout = ""
                    stderr = ""
                return Result()

            result = detect_hardware(sys_root, proc_root, no_virtualization)
            self.assertEqual(result["cpu"]["microcode_recommendation"]["package"], "intel-ucode")
            self.assertEqual(result["graphics"]["devices"][0]["vendor_id"], "0x8086")
            self.assertEqual(result["graphics"]["recommendations"][0]["profile"], "intel-graphics")
            self.assertEqual(result["pci_devices"][0]["driver"], "i915")
            self.assertFalse(result["side_effects"])

    def test_nvidia_requires_manual_review_and_hybrid_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sys_root = root / "sys"
            proc_root = root / "proc"
            proc_root.mkdir()
            (proc_root / "cpuinfo").write_text("processor : 0\n")
            for address, vendor in (
                ("0000:00:02.0", "0x8086"),
                ("0000:01:00.0", "0x10de"),
            ):
                device = sys_root / "bus/pci/devices" / address
                device.mkdir(parents=True)
                (device / "vendor").write_text(vendor + "\n")
                (device / "device").write_text("0x1234\n")
                (device / "class").write_text("0x030000\n")

            result = detect_hardware(
                sys_root,
                proc_root,
                runner=lambda *args, **kwargs: type("Result", (), {"returncode": 1, "stdout": ""})(),
            )
            self.assertTrue(result["graphics"]["hybrid_graphics"])
            nvidia = next(
                item for item in result["graphics"]["recommendations"]
                if item["profile"] == "nvidia-graphics"
            )
            self.assertTrue(nvidia["manual_review_required"])


class ProfileTests(unittest.TestCase):
    def test_modify_profile_never_contains_disk_or_bootloader_steps(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/modify/settings.conf").read_text(encoding="utf-8")
        sequence = profile.split("sequence:", 1)[1].split("branding:", 1)[0]
        for forbidden in ("partition", "mount", "bootloader", "fstab", "umount"):
            self.assertNotIn("- " + forbidden, sequence)
        self.assertIn("dont-chroot: true", profile)
        self.assertIn("oem-setup: true", profile)

    def test_modify_profile_runs_n0ctosusers_view_and_jobs(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/modify/settings.conf").read_text(encoding="utf-8")
        sequence = profile.split("sequence:", 1)[1].split("branding:", 1)[0]
        self.assertEqual(sequence.count("n0ctosusers@accounts"), 2)
        self.assertEqual(sequence.count("n0ctosusers@apps"), 2)

    def test_unprivileged_modify_profile_contains_only_user_preferences_step(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/modify-user/settings.conf").read_text(encoding="utf-8")
        sequence = profile.split("sequence:", 1)[1].split("branding:", 1)[0]
        self.assertEqual(sequence.count("n0ctosusers"), 2)
        for forbidden in ("partition", "mount", "bootloader", "users", "locale", "keyboard", "localecfg", "services"):
            self.assertNotIn("- " + forbidden, sequence)
        self.assertIn("dont-chroot: true", profile)
        self.assertIn("oem-setup: true", profile)

    def test_install_profile_replaces_stock_users_with_n0ctosusers_accounts(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/install/settings.conf").read_text(encoding="utf-8")
        sequence = profile.split("sequence:", 1)[1].split("branding:", 1)[0]
        self.assertNotIn("\n  - users\n", sequence)
        self.assertEqual(sequence.count("n0ctosusers@accounts"), 2)
        self.assertEqual(sequence.count("n0ctosusers@apps"), 2)

    def test_install_profile_retains_partition_and_bootloader_steps(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/install/settings.conf").read_text(encoding="utf-8")
        self.assertIn("- partition", profile)
        self.assertIn("- bootloader", profile)


class SystemApplyAuthorizationTests(unittest.TestCase):
    def test_self_only_preference_update_does_not_require_admin(self):
        class Store:
            def __init__(self):
                self.saved_preferences = None

            def load_system(self):
                return empty_system_config(), False

            def load_preferences(self, context):
                return empty_preferences(), False

            def save_preferences(self, value, context):
                self.saved_preferences = (value, context)

        context = UserContext(uid=1000, gid=1000, home=Path("/home/test"))
        store = Store()
        template = {
            "schema_version": 1,
            "system": {},
            "preferences": {
                "xdg_defaults": {"text/html": "browser.desktop"},
            },
        }

        with patch("n0ct_setup.engine.resolve_user_context", return_value=context), patch(
            "n0ct_setup.engine.require_administrator_caller",
            side_effect=AssertionError("self-only preference updates must not require admin"),
        ), patch("n0ct_setup.engine.apply_xdg_defaults") as apply_defaults:
            result = apply_template(template, store=store, target_uid=context.uid)

        apply_defaults.assert_called_once()

        self.assertFalse(result["dry_run"])
        self.assertEqual(
            store.saved_preferences[0]["xdg_defaults"]["text/html"],
            "browser.desktop",
        )
        self.assertEqual(store.saved_preferences[1], context)

    def test_system_changes_require_authorized_admin_caller(self):
        class Store:
            def load_system(self):
                return empty_system_config(), False

        template = {
            "schema_version": 1,
            "system": {"settings": {"power": {"profile": "balanced"}}},
            "preferences": {},
        }

        with patch(
            "n0ct_setup.engine.require_administrator_caller",
            side_effect=PermissionError("caller is not an administrator"),
        ):
            with self.assertRaisesRegex(PermissionError, "not an administrator"):
                apply_template(template, store=Store())



class PowerPersistenceTests(unittest.TestCase):
    def test_power_apply_failure_does_not_write_system_configuration(self):
        class Store:
            def __init__(self):
                self.saved = False

            def load_system(self):
                return empty_system_config(), False

            def save_system(self, value):
                self.saved = True

        store = Store()
        template = {
            "schema_version": 1,
            "system": {
                "settings": {
                    "power": {
                        "profile": "balanced",
                    },
                },
            },
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.enable_power_restore"
        ), patch(
            "n0ct_setup.engine.apply_power_settings",
            side_effect=RuntimeError("firmware rejected power setting"),
        ):
            with self.assertRaisesRegex(RuntimeError, "firmware rejected"):
                apply_template(template, store=store)

        self.assertFalse(store.saved)

    def test_fresh_target_defers_hardware_power_writes(self):
        class Store:
            def __init__(self):
                self.saved = False

            def load_system(self):
                return empty_system_config(), False

            def save_system(self, value):
                self.saved = True
                self.value = value

        store = Store()
        template = {
            "schema_version": 1,
            "system": {
                "settings": {
                    "power": {
                        "profile": "balanced",
                    },
                },
            },
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.apply_power_settings"
        ) as apply_runtime, patch(
            "n0ct_setup.engine.enable_power_restore"
        ) as enable_restore:
            apply_template(template, store=store, target_system=True)

        apply_runtime.assert_not_called()
        enable_restore.assert_called_once_with(target_system=True)
        self.assertTrue(store.saved)
        self.assertEqual(store.value["settings"]["power"]["profile"], "balanced")


class PatchPersistenceTests(unittest.TestCase):
    def test_removing_manually_installed_environment_uses_package_inventory(self):
        initial = empty_system_config()
        template = {
            "schema_version": 1,
            "system": {"remove": {"environments": ["gaming-steam"]}},
            "preferences": {},
        }
        inventory_before = {"available": True, "components": ["gaming-steam"], "package_count": 1}
        inventory_after = {"available": True, "components": [], "package_count": 0}
        with patch(
            "n0ct_setup.engine.detect_installed_environment_components",
            side_effect=[inventory_before, inventory_after],
        ), patch(
            "n0ct_setup.engine.require_administrator_caller"
        ), patch("n0ct_setup.engine.dispatch_explicit_batch"):
            class Store:
                def load_system(self):
                    return initial, False
                def save_system(self, value):
                    self.value = value
            store = Store()
            apply_template(template, store=store)

        self.assertEqual(store.value["installed"]["environments"], [])

    def test_addition_remains_owned_when_package_was_already_manually_installed(self):
        initial = empty_system_config()
        template = {
            "schema_version": 1,
            "system": {"add": {"environments": ["gaming-steam"]}},
            "preferences": {},
        }
        inventory = {"available": True, "components": ["gaming-steam"], "package_count": 1}
        with patch("n0ct_setup.engine.detect_installed_environment_components", return_value=inventory), patch(
            "n0ct_setup.engine.require_administrator_caller"
        ), patch("n0ct_setup.engine.dispatch_explicit_batch"):
            class Store:
                def load_system(self):
                    return initial, False
                def save_system(self, value):
                    self.value = value
            store = Store()
            apply_template(template, store=store)

        self.assertEqual(store.value["installed"]["environments"], ["gaming-steam"])

    def test_patch_failure_never_writes_system_configuration(self):
        class Store:
            def __init__(self):
                self.saved = False

            def load_system(self):
                return empty_system_config(), False

            def save_system(self, value):
                self.saved = True

        store = Store()
        template = {
            "schema_version": 1,
            "system": {"add": {"environments": ["gaming-steam"]}},
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.detect_installed_environment_components",
            return_value={"available": True, "components": [], "package_count": 0},
        ), patch(
            "n0ct_setup.engine.dispatch_explicit_batch",
            side_effect=RuntimeError("patch batch failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "patch batch failed"):
                apply_template(template, store=store)

        self.assertFalse(store.saved)


class InstalledEnvironmentInventoryTests(unittest.TestCase):
    def test_detects_installed_packages_and_one_shared_editor_owner(self):
        from n0ct_setup.inventory import detect_installed_environment_components

        result = detect_installed_environment_components(
            runner=lambda command, **kwargs: SimpleNamespace(
                returncode=0, stdout="steam\nvisual-studio-code-bin\n", stderr=""
            ),
            patches_dir=PATCH_ROOT,
        )

        self.assertTrue(result["available"])
        self.assertIn("gaming-steam", result["components"])
        vscode = [item for item in result["components"] if "vscode" in item]
        self.assertEqual(vscode, ["development-vscode"])

    def test_unavailable_pacman_database_is_not_reported_as_empty_success(self):
        from n0ct_setup.inventory import detect_installed_environment_components

        result = detect_installed_environment_components(
            runner=lambda command, **kwargs: SimpleNamespace(
                returncode=1, stdout="", stderr="database unavailable"
            )
        )
        self.assertFalse(result["available"])
        self.assertEqual(result["components"], [])


class AccountOperationTests(unittest.TestCase):
    def _shell_fixture(self, root):
        shell_dir = root / "bin"
        shell_dir.mkdir()
        bash = shell_dir / "bash"
        bash.write_text("#!/bin/sh\n")
        bash.chmod(0o755)
        shells_file = root / "shells"
        shells_file.write_text(f"{bash}\n")
        return bash, shells_file

    def test_shell_discovery_omits_disabled_and_missing_shells(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shell_dir = root / "bin"
            shell_dir.mkdir()
            bash = shell_dir / "bash"
            nologin = shell_dir / "nologin"
            false_shell = shell_dir / "false"
            missing = shell_dir / "missing"
            for shell in (bash, nologin, false_shell):
                shell.write_text("#!/bin/sh\n")
                shell.chmod(0o755)
            shells_file = root / "shells"
            shells_file.write_text(
                f"{bash}\n{nologin}\n{false_shell}\n{missing}\n"
            )

            self.assertEqual(
                [item["path"] for item in available_shells(shells_file)],
                [str(bash)],
            )

    def test_create_account_passes_password_only_to_chpasswd_stdin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            shell, shells_file = self._shell_fixture(root)
            account = SimpleNamespace(pw_uid=2201, pw_name="newuser")
            lookups = iter((KeyError("missing"), account))
            calls = []

            def get_account(_username):
                value = next(lookups)
                if isinstance(value, BaseException):
                    raise value
                return value

            def fake_runner(command, **kwargs):
                calls.append((command, kwargs))
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("n0ct_setup.account_ops.require_administrator_caller"), patch(
                "n0ct_setup.account_ops.pwd.getpwnam",
                side_effect=get_account,
            ), patch(
                "n0ct_setup.account_ops.grp.getgrnam",
                return_value=SimpleNamespace(gr_gid=10),
            ), patch(
                "n0ct_setup.account_ops.shutil.which",
                side_effect=lambda command: f"/usr/bin/{command}",
            ), patch("n0ct_setup.account_ops.os.chmod"), patch(
                "n0ct_setup.account_ops._ensure_default_groups"
            ), patch("n0ct_setup.account_ops._ensure_admin_sudoers"):
                result = create_local_account(
                    "newuser",
                    "New User",
                    str(shell),
                    "SafePassphrase123!",
                    administrator=True,
                    runner=fake_runner,
                    shells_file=shells_file,
                )

            self.assertTrue(result["created"])
            self.assertEqual(result["uid"], 2201)
            self.assertTrue(result["administrator"])
            self.assertEqual(len(calls), 2)
            self.assertIn("--groups", calls[0][0])
            groups_arg = calls[0][0][calls[0][0].index("--groups") + 1]
            for group in ("users", "lp", "video", "network", "storage", "audio"):
                self.assertIn(group, groups_arg.split(","))
            self.assertNotIn("SafePassphrase123!", calls[0][0])
            self.assertEqual(calls[1][0], ["/usr/bin/chpasswd"])
            self.assertEqual(calls[1][1]["input"], "newuser:SafePassphrase123!\n")
            self.assertNotIn("SafePassphrase123!", calls[1][0])

    def test_create_account_removes_new_account_when_password_setup_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            shell, shells_file = self._shell_fixture(Path(temporary))
            calls = []

            def fake_runner(command, **kwargs):
                calls.append(command)
                if command[0] == "/usr/bin/chpasswd":
                    return SimpleNamespace(returncode=1, stdout="", stderr="PAM rejected password")
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("n0ct_setup.account_ops.require_administrator_caller"), patch(
                "n0ct_setup.account_ops.pwd.getpwnam",
                side_effect=[KeyError("missing"), SimpleNamespace(pw_uid=2201, pw_name="newuser")]
            ), patch(
                "n0ct_setup.account_ops.shutil.which",
                side_effect=lambda command: f"/usr/bin/{command}",
            ), patch("n0ct_setup.account_ops.os.chmod"), patch(
                "n0ct_setup.account_ops._ensure_default_groups"
            ):
                with self.assertRaisesRegex(RuntimeError, "account setup failed; the newly created account was removed"):
                    create_local_account(
                        "newuser",
                        "New User",
                        str(shell),
                        "SafePassphrase123!",
                        runner=fake_runner,
                        shells_file=shells_file,
                    )

            self.assertEqual(
                [Path(command[0]).name for command in calls],
                ["useradd", "chpasswd", "userdel"],
            )
            self.assertIn("--remove", calls[2])

    def test_create_account_rejects_invalid_shell_and_password(self):
        with patch("n0ct_setup.account_ops.require_administrator_caller"):
            for password in ("short", "contains:colon", "contains\nnewline"):
                with self.subTest(password=password):
                    with self.assertRaises(ValueError):
                        create_local_account(
                            "newuser", "New User", "/bin/bash", password
                        )

    def test_update_account_keeps_password_off_command_line(self):
        account = SimpleNamespace(
            pw_uid=2201, pw_name="newuser", pw_gid=2201,
            pw_gecos="Old Name", pw_shell="/bin/bash",
        )
        calls = []

        def fake_runner(command, **kwargs):
            calls.append((command, kwargs))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("n0ct_setup.account_ops.os.geteuid", return_value=0), patch(
            "n0ct_setup.account_ops.resolve_user_context"
        ), patch("n0ct_setup.account_ops.pwd.getpwuid", return_value=account), patch(
            "n0ct_setup.account_ops.pwd.getpwnam", return_value=account
        ), patch("n0ct_setup.account_ops.available_shells", return_value=[
            {"path": "/bin/bash", "name": "bash"}
        ]), patch("n0ct_setup.account_ops.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"), patch(
            "n0ct_setup.account_ops.grp.getgrall", return_value=[]
        ):
            result = update_local_account(
                2201, full_name="New Name", shell="/bin/bash",
                password="SafePassphrase123!", runner=fake_runner,
            )

        self.assertTrue(result["updated"])
        self.assertEqual(calls[0][0][-1], "newuser")
        self.assertNotIn("SafePassphrase123!", calls[0][0])
        self.assertEqual(calls[1][0], ["/usr/bin/chpasswd"])
        self.assertEqual(calls[1][1]["input"], "newuser:SafePassphrase123!\n")
        self.assertNotIn("SafePassphrase123!", calls[1][0])

    def test_update_account_refuses_administrator_change_without_admin(self):
        account = SimpleNamespace(pw_uid=2201, pw_name="newuser", pw_gid=2201)
        with patch("n0ct_setup.account_ops.os.geteuid", return_value=0), patch(
            "n0ct_setup.account_ops.resolve_user_context"
        ), patch("n0ct_setup.account_ops.pwd.getpwuid", return_value=account), patch(
            "n0ct_setup.account_ops.require_administrator_caller",
            side_effect=PermissionError("admin required"),
        ):
            with self.assertRaisesRegex(PermissionError, "admin required"):
                update_local_account(2201, administrator=True)



    def test_default_groups_are_created_like_calamares_users_module(self):
        existing = {"users"}
        calls = []

        def get_group(name):
            if name in existing:
                return SimpleNamespace(gr_gid=100)
            raise KeyError(name)

        def fake_runner(command, **kwargs):
            calls.append(command)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("n0ct_setup.account_ops.grp.getgrnam", side_effect=get_group), patch(
            "n0ct_setup.account_ops.shutil.which", return_value="/usr/bin/groupadd"
        ):
            _ensure_default_groups(fake_runner)

        created = {command[-1]: command for command in calls}
        self.assertEqual(
            set(created),
            {"lp", "video", "network", "storage", "wheel", "audio", "nopasswdlogin"},
        )
        self.assertIn("--system", created["wheel"])
        self.assertIn("--system", created["nopasswdlogin"])
        self.assertNotIn("--system", created["lp"])

    def test_default_groups_require_the_users_group_to_exist(self):
        with patch("n0ct_setup.account_ops.grp.getgrnam", side_effect=KeyError), patch(
            "n0ct_setup.account_ops.shutil.which", return_value="/usr/bin/groupadd"
        ):
            with self.assertRaisesRegex(RuntimeError, "required system group users is missing"):
                _ensure_default_groups(runner=lambda *_args, **_kwargs: None)

    def test_default_sudoers_policy_is_safe_and_read_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            sudoers_file = Path(temporary) / "sudoers.d" / "10-n0ctos-admins"
            _ensure_admin_sudoers(sudoers_file)
            self.assertEqual(sudoers_file.read_text(), "%wheel ALL=(ALL) ALL\n")
            self.assertEqual(sudoers_file.stat().st_mode & 0o777, 0o440)

    def test_delete_account_refuses_current_user(self):
        with patch("n0ct_setup.account_ops.require_administrator_caller"), patch(
            "n0ct_setup.account_ops.os.geteuid", return_value=0
        ), patch("n0ct_setup.account_ops.invoking_uid", return_value=2201):
            with self.assertRaisesRegex(PermissionError, "currently logged-in"):
                delete_local_account(2201)



class UserContextTests(unittest.TestCase):
    @staticmethod
    def fake_account(uid, name=None, gid=1000, home=None, gecos="", shell="/bin/bash"):
        return SimpleNamespace(
            pw_uid=uid,
            pw_gid=gid,
            pw_name=name or f"test{uid}",
            pw_dir=home or f"/home/test{uid}",
            pw_gecos=gecos,
            pw_shell=shell,
        )

    def test_unprivileged_user_cannot_target_another_uid(self):
        with patch("n0ct_setup.users.os.getuid", return_value=1000), patch(
            "n0ct_setup.users.os.geteuid", return_value=1000
        ), patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(PermissionError):
                resolve_user_context(1001)

    def test_root_cannot_have_desktop_preferences(self):
        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(PermissionError):
                resolve_user_context(0)

    def test_root_escalated_from_non_admin_can_edit_only_the_invoker(self):
        account = self.fake_account(1000, "ordinary")

        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"SUDO_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=account
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=KeyError
        ):
            own = resolve_user_context()
            self.assertEqual(own.uid, 1000)
            with self.assertRaises(PermissionError):
                resolve_user_context(1001)

    def test_root_escalated_from_wheel_admin_can_edit_another_account(self):
        admin = self.fake_account(1000, "admin", gid=1000)
        target = self.fake_account(1001, "target", gid=1001, home="/home/target")
        accounts = {1000: admin, 1001: target}

        def get_account(uid):
            return accounts[uid]

        def get_group(name):
            if name == "wheel":
                return SimpleNamespace(gr_gid=10)
            raise KeyError(name)

        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"PKEXEC_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", side_effect=get_account
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000, 10]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=get_group
        ):
            context = resolve_user_context(1001)
            self.assertEqual(context.uid, 1001)
            self.assertEqual(context.home, Path("/home/target"))

    def test_direct_root_can_manage_accounts_but_not_root_preferences(self):
        target = self.fake_account(1001, "target")
        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=target
        ):
            self.assertEqual(resolve_user_context(1001).uid, 1001)
            with self.assertRaises(PermissionError):
                resolve_user_context(0)

    def test_account_creation_denied_for_elevated_non_admin(self):
        caller = self.fake_account(1000, "ordinary")

        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"SUDO_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=caller
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=KeyError
        ):
            with self.assertRaises(PermissionError):
                require_administrator_caller()

    def test_account_creation_allowed_for_wheel_admin(self):
        admin = self.fake_account(1000, "admin")

        def get_group(name):
            if name == "wheel":
                return SimpleNamespace(gr_gid=10)
            raise KeyError(name)

        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"PKEXEC_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=admin
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000, 10]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=get_group
        ):
            self.assertEqual(require_administrator_caller(), 1000)

    def test_direct_root_can_create_accounts(self):
        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {}, clear=True):
            self.assertEqual(require_administrator_caller(), 0)

    def test_admin_account_list_contains_human_accounts_only_and_no_home_paths(self):
        current = self.fake_account(1000, "admin", gecos="Admin Person,Room 1", shell="/bin/zsh")
        target = self.fake_account(1001, "target", gecos="Target Person", shell="/bin/bash")
        records = [
            self.fake_account(0, "root", home="/root"),
            self.fake_account(999, "system"),
            current,
            target,
            self.fake_account(1002, "daemon", shell="/usr/bin/nologin"),
        ]

        def account_group(name):
            if name == "wheel":
                return SimpleNamespace(gr_gid=10)
            raise KeyError(name)

        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"PKEXEC_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=current
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000, 10]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=account_group
        ), patch("n0ct_setup.users.pwd.getpwall", return_value=records), patch(
            "n0ct_setup.users._minimum_user_uid", return_value=1000
        ):
            result = list_accessible_accounts()

        self.assertTrue(result["can_manage_others"])
        self.assertEqual([item["username"] for item in result["accounts"]], ["admin", "target"])
        self.assertEqual(result["accounts"][0]["full_name"], "Admin Person")
        self.assertTrue(result["accounts"][0]["is_current"])
        self.assertFalse(result["accounts"][1]["is_current"])
        self.assertNotIn("home", result["accounts"][0])
        self.assertNotIn("gid", result["accounts"][0])

    def test_non_admin_elevated_account_list_contains_only_original_caller(self):
        caller = self.fake_account(1000, "ordinary", gecos="Ordinary User")
        with patch("n0ct_setup.users.os.getuid", return_value=0), patch(
            "n0ct_setup.users.os.geteuid", return_value=0
        ), patch.dict("os.environ", {"PKEXEC_UID": "1000"}, clear=True), patch(
            "n0ct_setup.users.pwd.getpwuid", return_value=caller
        ), patch("n0ct_setup.users.os.getgrouplist", return_value=[1000]), patch(
            "n0ct_setup.users.grp.getgrnam", side_effect=KeyError
        ), patch("n0ct_setup.users.pwd.getpwall", side_effect=AssertionError("must not enumerate accounts")):
            result = list_accessible_accounts()

        self.assertFalse(result["can_manage_others"])
        self.assertEqual(len(result["accounts"]), 1)
        self.assertEqual(result["accounts"][0]["uid"], 1000)
        self.assertEqual(result["accounts"][0]["username"], "ordinary")
        self.assertTrue(result["accounts"][0]["is_current"])


class XdgTests(unittest.TestCase):
    def test_applies_defaults_without_shell(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            applications = home / ".local/share/applications"
            applications.mkdir(parents=True)
            (applications / "browser.desktop").write_text("[Desktop Entry]\n")
            calls = []

            def fake_run(command, **kwargs):
                calls.append((command, kwargs))
                class Result:
                    returncode = 0
                    stdout = ""
                    stderr = ""
                return Result()

            with patch("n0ct_setup.xdg.shutil.which", return_value="/usr/bin/xdg-mime"):
                result = apply_xdg_defaults(
                    {"x-scheme-handler/https": "browser.desktop"},
                    home,
                    runner=fake_run,
                    environ={"HOME": str(home)},
                )

            self.assertEqual(len(calls), 1)
            self.assertEqual(
                calls[0][0],
                ["/usr/bin/xdg-mime", "default", "browser.desktop", "x-scheme-handler/https"],
            )
            self.assertIn("set x-scheme-handler/https", result[0])

    def test_rejects_missing_desktop_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch("n0ct_setup.xdg.shutil.which", return_value="/usr/bin/xdg-mime"):
                with self.assertRaisesRegex(RuntimeError, "missing.desktop is not installed"):
                    apply_xdg_defaults(
                        {"text/html": "missing.desktop"},
                        Path(temporary),
                        runner=lambda *args, **kwargs: self.fail("must not run"),
                    )

    def test_clears_only_the_selected_user_mime_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            config_home = home / ".config"
            config_home.mkdir()
            mimeapps = config_home / "mimeapps.list"
            mimeapps.write_text(
                "[Default Applications]\n"
                "text/html=browser.desktop;\n"
                "application/pdf=reader.desktop;\n"
                "\n[Added Associations]\n"
                "text/html=browser.desktop;\n",
                encoding="utf-8",
            )

            result = apply_xdg_defaults(
                {"text/html": None},
                home,
                environ={
                    "HOME": str(home),
                    "XDG_CONFIG_HOME": str(config_home),
                    "XDG_DATA_HOME": str(home / ".local/share"),
                },
            )

            content = mimeapps.read_text(encoding="utf-8")
            self.assertIn("cleared text/html", result[0])
            self.assertNotIn("text/html=browser.desktop;", content.split("[Added Associations]")[0])
            self.assertIn("application/pdf=reader.desktop;", content)
            self.assertIn("text/html=browser.desktop;", content.split("[Added Associations]")[1])

    def test_reconcile_xdg_defaults_tracks_user_overrides_and_clears_removed_handlers(self):
        from n0ct_setup.xdg import reconcile_xdg_defaults

        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            applications = home / ".local/share/applications"
            applications.mkdir(parents=True)
            (applications / "browser.desktop").write_text("[Desktop Entry]\n", encoding="utf-8")
            mimeapps = home / ".config/mimeapps.list"
            mimeapps.parent.mkdir(parents=True)
            mimeapps.write_text(
                "[Default Applications]\n"
                "text/html=browser.desktop;\n",
                encoding="utf-8",
            )

            class Store:
                def __init__(self):
                    self.preferences = {
                        "schema_version": 1,
                        "xdg_defaults": {
                            "text/html": "old-browser.desktop",
                            "application/pdf": "reader.desktop",
                        },
                        "keybindings": {},
                    }
                    self.saved = None

                def load_preferences(self, _context):
                    return self.preferences, True

                def save_preferences(self, value, context):
                    self.saved = (value, context)

            context = UserContext(uid=1000, gid=1000, home=home)
            store = Store()
            with patch("n0ct_setup.xdg.resolve_user_context", return_value=context):
                result = reconcile_xdg_defaults(target_uid=1000, store=store)

            self.assertTrue(result["available"])
            self.assertTrue(result["updated"])
            self.assertEqual(store.saved[0]["xdg_defaults"]["text/html"], "browser.desktop")
            self.assertIsNone(store.saved[0]["xdg_defaults"]["application/pdf"])
            self.assertEqual(store.saved[1], context)


class StoreTests(unittest.TestCase):
    def test_preferences_path_is_relative_to_home(self):
        self.assertEqual(
            preferences_path(Path("/home/test")),
            Path("/home/test/.config/N0ctOS/data/preferences.json"),
        )

    def test_system_config_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "system.json"
            store = ConfigStore(path)
            store.save_system(empty_system_config())
            loaded, exists = store.load_system()
            self.assertTrue(exists)
            self.assertEqual(loaded, empty_system_config())



class DomainResolverTests(unittest.TestCase):
    @staticmethod
    def catalog():
        catalog = export_catalog()
        domains = catalog["domains"]
        domains["environments"]["options"] = {
            "wayland": {
                "patches": {
                    "add": ["base/wayland.yaml"],
                    "remove": ["base/wayland-remove.yaml"],
                },
            },
        }
        domains["sessions"]["options"] = {
            "hyprland": {
                "requires": ["environments.wayland"],
                "patches": {
                    "add": ["sessions/hyprland.yaml"],
                    "remove": ["sessions/hyprland-remove.yaml"],
                },
            },
            "gnome": {
                "conflicts": ["sessions.hyprland"],
                "patches": {
                    "add": ["sessions/gnome.yaml"],
                    "remove": ["sessions/gnome-remove.yaml"],
                },
            },
        }
        domains["power_profiles"]["options"] = {
            "balanced": {
                "patches": {
                    "add": ["power/balanced.yaml"],
                    "remove": ["power/balanced-remove.yaml"],
                },
            },
            "performance": {
                "patches": {
                    "add": ["power/performance.yaml"],
                    "remove": ["power/performance-remove.yaml"],
                },
            },
        }
        return catalog

    def test_dependencies_are_added_before_selected_option(self):
        result = resolve_selections(
            {"sessions": ["hyprland"]},
            {},
            installed={},
            catalog=self.catalog(),
        )
        self.assertEqual(
            result["add_order"],
            ["environments.wayland", "sessions.hyprland"],
        )
        self.assertEqual(
            result["patches"],
            ["base/wayland.yaml", "sessions/hyprland.yaml"],
        )
        self.assertEqual(result["add"], {
            "environments": ["wayland"],
            "sessions": ["hyprland"],
        })

    def test_installed_dependency_is_not_reapplied(self):
        result = resolve_selections(
            {"sessions": ["hyprland"]},
            {},
            installed={"environments": ["wayland"]},
            catalog=self.catalog(),
        )
        self.assertEqual(result["add_order"], ["sessions.hyprland"])
        self.assertEqual(result["patches"], ["sessions/hyprland.yaml"])

    def test_conflicts_are_checked_against_installed_components(self):
        with self.assertRaisesRegex(ValueError, "conflicts with selected option"):
            resolve_selections(
                {"sessions": ["gnome"]},
                {},
                installed={"sessions": ["hyprland"], "environments": ["wayland"]},
                catalog=self.catalog(),
            )

    def test_dependency_cannot_be_removed_while_consumer_remains(self):
        with self.assertRaisesRegex(ValueError, "still requires it"):
            resolve_selections(
                {},
                {"environments": ["wayland"]},
                installed={"environments": ["wayland"], "sessions": ["hyprland"]},
                catalog=self.catalog(),
            )

    def test_removals_are_ordered_dependent_before_dependency(self):
        result = resolve_selections(
            {},
            {"sessions": ["hyprland"], "environments": ["wayland"]},
            installed={"environments": ["wayland"], "sessions": ["hyprland"]},
            catalog=self.catalog(),
        )
        self.assertEqual(
            result["remove_order"],
            ["sessions.hyprland", "environments.wayland"],
        )
        self.assertEqual(
            result["patches"],
            ["sessions/hyprland-remove.yaml", "base/wayland-remove.yaml"],
        )

    def test_single_selection_domain_requires_explicit_replacement(self):
        catalog = self.catalog()
        with self.assertRaisesRegex(ValueError, "allows one selection"):
            resolve_selections(
                {"power_profiles": ["balanced", "performance"]},
                {},
                installed={},
                catalog=catalog,
            )

        result = resolve_selections(
            {"power_profiles": ["performance"]},
            {"power_profiles": ["balanced"]},
            installed={"power_profiles": ["balanced"]},
            catalog=catalog,
        )
        self.assertEqual(result["patches"], [
            "power/balanced-remove.yaml",
            "power/performance.yaml",
        ])

    def test_dependency_cycles_are_rejected(self):
        catalog = self.catalog()
        catalog["domains"]["environments"]["options"]["wayland"]["requires"] = [
            "sessions.hyprland"
        ]
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            resolve_selections(
                {"sessions": ["hyprland"]},
                {},
                installed={},
                catalog=catalog,
            )

    def test_patch_mapping_cannot_escape_patch_directory(self):
        catalog = self.catalog()
        catalog["domains"]["sessions"]["options"]["hyprland"]["patches"]["add"] = [
            "../outside.yaml"
        ]
        with self.assertRaisesRegex(ValueError, "paths relative"):
            resolve_selections(
                {"sessions": ["hyprland"]},
                {},
                installed={},
                catalog=catalog,
            )

    def test_template_validation_checks_domain_expressions(self):
        template = {
            "schema_version": 1,
            "system": {"add": {"sessions": ["gnome", "hyprland"]}},
            "preferences": {},
        }
        with self.assertRaisesRegex(ValueError, "conflicts with selected option"):
            validate_template(template, catalog=self.catalog())

    def test_template_cannot_add_and_remove_same_option(self):
        template = {
            "schema_version": 1,
            "system": {
                "add": {"sessions": ["hyprland"]},
                "remove": {"sessions": ["hyprland"]},
            },
            "preferences": {},
        }
        with self.assertRaisesRegex(ValueError, "cannot be added and removed"):
            validate_template(template, catalog=self.catalog())


class EnvironmentInventoryReconciliationTests(unittest.TestCase):
    def test_detected_components_are_persisted_without_overwriting_other_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            system_file = Path(temporary) / "system.json"
            store = ConfigStore(system_file)
            initial = empty_system_config()
            initial["installed"]["environments"] = ["gaming-lutris"]
            initial["settings"]["unrelated"] = {"keep": True}
            store.save_system(initial)

            patch_root = Path(temporary) / "patches"
            patch_root.mkdir()
            (patch_root / "steam.add.yaml").write_text(
                "packages:\n  add:\n    - steam\n", encoding="utf-8"
            )
            (patch_root / "lutris.add.yaml").write_text(
                "packages:\n  add:\n    - lutris\n", encoding="utf-8"
            )
            catalog = {
                "domains": {
                    "environments": {
                        "options": {
                            "gaming-steam": {"patches": {"add": ["steam.add.yaml"]}},
                            "gaming-lutris": {"patches": {"add": ["lutris.add.yaml"]}},
                        },
                    },
                },
            }

            def runner(command, **kwargs):
                return SimpleNamespace(returncode=0, stdout="steam\n", stderr="")

            with patch("n0ct_setup.inventory.require_administrator_caller"):
                result = reconcile_installed_environment_components(
                    store=store,
                    catalog=catalog,
                    runner=runner,
                    patches_dir=patch_root,
                )

            saved, exists = store.load_system()
            self.assertTrue(exists)
            self.assertTrue(result["available"])
            self.assertEqual(result["added"], ["gaming-steam"])
            self.assertEqual(result["removed"], ["gaming-lutris"])
            self.assertEqual(saved["installed"]["environments"], ["gaming-steam"])
            self.assertEqual(saved["settings"]["unrelated"], {"keep": True})

    def test_unavailable_package_inventory_does_not_modify_system_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            system_file = Path(temporary) / "system.json"
            store = ConfigStore(system_file)
            initial = empty_system_config()
            initial["installed"]["environments"] = ["gaming-lutris"]
            store.save_system(initial)

            def unavailable(command, **kwargs):
                return SimpleNamespace(returncode=1, stdout="", stderr="package database unavailable")

            with patch("n0ct_setup.inventory.require_administrator_caller"):
                result = reconcile_installed_environment_components(
                    store=store,
                    catalog={"domains": {"environments": {"options": {}}}},
                    runner=unavailable,
                )

            saved, _ = store.load_system()
            self.assertFalse(result["available"])
            self.assertFalse(result["updated"])
            self.assertEqual(saved["installed"]["environments"], ["gaming-lutris"])


class ApplicationInventoryReconciliationTests(unittest.TestCase):
    def test_saved_browser_ownership_is_replaced_by_actual_package_inventory(self):
        from n0ct_setup.inventory import reconcile_installed_application_components

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ConfigStore(root / "system.json")
            initial = empty_system_config()
            initial["installed"]["applications"] = ["chromium", "firefox"]
            store.save_system(initial)

            patch_root = root / "patches"
            patch_root.mkdir()
            (patch_root / "chromium.add.yaml").write_text(
                "packages:\n  add:\n    - chromium\n", encoding="utf-8"
            )
            (patch_root / "firefox.add.yaml").write_text(
                "packages:\n  add:\n    - firefox\n", encoding="utf-8"
            )
            catalog = {
                "domains": {
                    "applications": {
                        "options": {
                            "chromium": {"patches": {"add": ["chromium.add.yaml"]}},
                            "firefox": {"patches": {"add": ["firefox.add.yaml"]}},
                        },
                    },
                },
            }

            runner = lambda command, **kwargs: SimpleNamespace(
                returncode=0, stdout="chromium\n", stderr=""
            )
            with patch("n0ct_setup.inventory.require_administrator_caller"):
                result = reconcile_installed_application_components(
                    store=store,
                    catalog=catalog,
                    runner=runner,
                    patches_dir=patch_root,
                )

            saved, exists = store.load_system()
            self.assertTrue(exists)
            self.assertTrue(result["available"])
            self.assertEqual(result["components"], ["chromium"])
            self.assertEqual(result["added"], [])
            self.assertEqual(result["removed"], ["firefox"])
            self.assertEqual(saved["installed"]["applications"], ["chromium"])


class SessionInventoryReconciliationTests(unittest.TestCase):
    def test_removed_sessions_and_greeter_are_cleared_from_saved_state(self):
        from n0ct_setup.inventory import reconcile_installed_session_components

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            system_root = root / "system"
            unit_dir = system_root / "usr/lib/systemd/system"
            unit_dir.mkdir(parents=True)
            (unit_dir / "sddm.service").write_text("[Unit]\\n", encoding="utf-8")
            display_manager = system_root / "etc/systemd/system/display-manager.service"
            display_manager.parent.mkdir(parents=True)
            display_manager.symlink_to("/usr/lib/systemd/system/sddm.service")

            patch_root = root / "patches"
            patch_root.mkdir()
            patch_contents = {
                "hyprland.add.yaml": "hyprland",
                "gnome.add.yaml": "gnome-shell",
                "gdm.add.yaml": "gdm",
                "sddm.add.yaml": "sddm",
            }
            for filename, package in patch_contents.items():
                (patch_root / filename).write_text(
                    f"packages:\n  add:\n    - {package}\n", encoding="utf-8"
                )

            catalog = {
                "domains": {
                    "window_managers": {
                        "options": {
                            "hyprland": {"patches": {"add": ["hyprland.add.yaml"]}},
                        },
                    },
                    "desktop_environments": {
                        "options": {
                            "gnome": {"patches": {"add": ["gnome.add.yaml"]}},
                        },
                    },
                    "greeters": {
                        "options": {
                            "gdm": {"patches": {"add": ["gdm.add.yaml"]}},
                            "sddm": {"patches": {"add": ["sddm.add.yaml"]}},
                        },
                    },
                },
            }

            store = ConfigStore(root / "system.json")
            initial = empty_system_config()
            initial["installed"]["window_managers"] = ["hyprland"]
            initial["installed"]["desktop_environments"] = ["gnome"]
            initial["installed"]["greeters"] = ["gdm"]
            initial["settings"]["sessions"] = {"default_greeter": "gdm"}
            store.save_system(initial)

            runner = lambda command, **kwargs: SimpleNamespace(
                returncode=0, stdout="sddm\n", stderr=""
            )
            with patch("n0ct_setup.inventory.require_administrator_caller"):
                result = reconcile_installed_session_components(
                    store=store,
                    catalog=catalog,
                    runner=runner,
                    system_root=system_root,
                    patches_dir=patch_root,
                )

            saved, exists = store.load_system()
            self.assertTrue(exists)
            self.assertTrue(result["available"])
            self.assertEqual(result["components"]["window_managers"], [])
            self.assertEqual(result["components"]["desktop_environments"], [])
            self.assertEqual(result["components"]["greeters"], ["sddm"])
            self.assertEqual(result["removed"]["window_managers"], ["hyprland"])
            self.assertEqual(result["removed"]["desktop_environments"], ["gnome"])
            self.assertEqual(result["removed"]["greeters"], ["gdm"])
            self.assertEqual(result["default_greeter"], "sddm")
            self.assertEqual(saved["installed"]["window_managers"], [])
            self.assertEqual(saved["installed"]["desktop_environments"], [])
            self.assertEqual(saved["installed"]["greeters"], ["sddm"])
            self.assertEqual(saved["settings"]["sessions"]["default_greeter"], "sddm")


class SharedEnvironmentResolverTests(unittest.TestCase):
    @staticmethod
    def catalog():
        return {
            "domains": {
                "environments": {
                    "scope": "system",
                    "selection": "multiple",
                    "options": {
                        "vscode-core": {
                            "shared_id": "editor-vscode",
                            "patches": {
                                "add": ["development/shared/vscode.add.yaml"],
                                "remove": ["development/shared/vscode.remove.yaml"],
                            },
                        },
                        "vscode-rust": {
                            "shared_id": "editor-vscode",
                            "patches": {
                                "add": ["development/shared/vscode.add.yaml"],
                                "remove": ["development/shared/vscode.remove.yaml"],
                            },
                        },
                    },
                },
            },
        }

    def test_second_profile_reuses_existing_shared_component(self):
        result = resolve_selections(
            {"environments": ["vscode-rust"]},
            {},
            installed={"environments": ["vscode-core"]},
            catalog=self.catalog(),
        )
        self.assertEqual(result["add"], {"environments": ["vscode-rust"]})
        self.assertEqual(result["patches"], [])

    def test_removing_one_owner_keeps_shared_component_installed(self):
        result = resolve_selections(
            {},
            {"environments": ["vscode-core"]},
            installed={"environments": ["vscode-core", "vscode-rust"]},
            catalog=self.catalog(),
        )
        self.assertEqual(result["remove"], {"environments": ["vscode-core"]})
        self.assertEqual(result["patches"], [])

    def test_last_owner_removal_runs_one_shared_remove_patch(self):
        result = resolve_selections(
            {},
            {"environments": ["vscode-core", "vscode-rust"]},
            installed={"environments": ["vscode-core", "vscode-rust"]},
            catalog=self.catalog(),
        )
        self.assertEqual(
            result["patches"],
            ["development/shared/vscode.remove.yaml"],
        )


class EnvironmentCatalogConflictTests(unittest.TestCase):
    def test_wine_and_wine_staging_cannot_be_selected_together(self):
        with self.assertRaisesRegex(ValueError, "conflicts with selected option"):
            resolve_selections(
                {"environments": ["gaming-wine", "gaming-wine-staging"]},
                {},
                installed={},
                catalog=export_catalog(),
            )

    def test_cpp_build_tools_reuse_core_package_owners(self):
        catalog = export_catalog()
        result = resolve_selections(
            {"environments": ["development-cpp-cmake", "development-cpp-ninja"]},
            {},
            installed={"environments": ["development-cmake", "development-ninja"]},
            catalog=catalog,
        )
        self.assertEqual(result["add"], {
            "environments": ["development-cpp-cmake", "development-cpp-ninja"],
        })
        self.assertEqual(result["patches"], [])

class EnvironmentRemovalApplyTests(unittest.TestCase):
    @staticmethod
    def _store_with_environment(identifier):
        class Store:
            def __init__(self):
                self.value = empty_system_config()
                self.value["installed"]["environments"] = [identifier]

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        return Store()

    def test_successful_environment_removal_clears_persisted_ownership(self):
        store = self._store_with_environment("minecraft-launcher")
        template = {
            "schema_version": 1,
            "system": {"remove": {"environments": ["minecraft-launcher"]}},
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.detect_installed_environment_components",
            side_effect=[
                {"available": True, "components": ["minecraft-launcher"]},
                {"available": True, "components": []},
            ],
        ), patch("n0ct_setup.engine.dispatch_explicit_batch") as dispatch:
            apply_template(template, store=store)

        dispatch.assert_called_once()
        self.assertNotIn("minecraft-launcher", store.value["installed"]["environments"])

    def test_failed_environment_removal_keeps_persisted_ownership(self):
        store = self._store_with_environment("minecraft-launcher")
        template = {
            "schema_version": 1,
            "system": {"remove": {"environments": ["minecraft-launcher"]}},
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.detect_installed_environment_components",
            return_value={"available": True, "components": ["minecraft-launcher"]},
        ), patch(
            "n0ct_setup.engine.dispatch_explicit_batch",
            side_effect=RuntimeError("package removal failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "package removal failed"):
                apply_template(template, store=store)

        self.assertIn("minecraft-launcher", store.value["installed"]["environments"])


class EnvironmentSettingsPersistenceTests(unittest.TestCase):
    def test_environment_settings_replace_snapshot_and_preserve_other_settings(self):
        initial = empty_system_config()
        initial["settings"] = {
            "environments": {
                "development.rust": {"channel": "nightly", "install-docs": True},
            },
            "unrelated": {"keep": True},
        }

        class Store:
            def __init__(self):
                self.value = initial

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        store = Store()
        template = {
            "schema_version": 1,
            "system": {
                "settings": {
                    "environments": {
                        "development.rust": {"channel": "stable"},
                    },
                },
            },
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"):
            apply_template(template, store=store)

        self.assertEqual(
            store.value["settings"]["environments"],
            {"development.rust": {"channel": "stable"}},
        )
        self.assertEqual(store.value["settings"]["unrelated"], {"keep": True})

    def test_empty_environment_settings_snapshot_removes_previous_profile_settings(self):
        initial = empty_system_config()
        initial["settings"] = {
            "environments": {"development.python": {"preferred-env-tool": "poetry"}},
            "unrelated": {"keep": True},
        }

        class Store:
            def __init__(self):
                self.value = initial

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        store = Store()
        template = {
            "schema_version": 1,
            "system": {"settings": {"environments": {}}},
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"):
            apply_template(template, store=store)

        self.assertEqual(store.value["settings"]["environments"], {})
        self.assertEqual(store.value["settings"]["unrelated"], {"keep": True})


class StartupTests(unittest.TestCase):
    def test_startup_merges_system_defaults_with_user_overrides(self):
        context = UserContext(uid=1000, gid=1000, home=Path("/home/test"))
        system = {
            "settings": {
                "xdg_defaults": {
                    "text/html": "system-browser.desktop",
                    "application/pdf": "system-pdf.desktop",
                },
            },
        }
        preferences = {
            "xdg_defaults": {
                "text/html": "user-browser.desktop",
                "application/pdf": None,
                "x-scheme-handler/https": "user-browser.desktop",
            },
        }

        class Store:
            def load_system(self):
                return system, True

            def load_preferences(self, _context):
                return preferences, True

        with patch("n0ct_setup.startup.current_user_context", return_value=context), patch(
            "n0ct_setup.startup.apply_xdg_defaults",
            return_value=["applied defaults"],
        ) as apply:
            result = run_startup(store=Store(), dry_run=True)

        self.assertEqual(result, ["applied defaults"])
        defaults = apply.call_args.args[0]
        self.assertEqual(defaults, {
            "text/html": "user-browser.desktop",
            "application/pdf": None,
            "x-scheme-handler/https": "user-browser.desktop",
        })
        self.assertEqual(apply.call_args.args[1], context.home)
        self.assertTrue(apply.call_args.kwargs["dry_run"])
        self.assertEqual(apply.call_args.kwargs["environ"]["HOME"], "/home/test")

    def test_system_defaults_apply_even_when_user_preferences_do_not_exist(self):
        context = UserContext(uid=1000, gid=1000, home=Path("/home/test"))
        system = {"settings": {"xdg_defaults": {"text/html": "system-browser.desktop"}}}

        class Store:
            def load_system(self):
                return system, True

            def load_preferences(self, _context):
                return empty_preferences(), False

        with patch("n0ct_setup.startup.current_user_context", return_value=context), patch(
            "n0ct_setup.startup.apply_xdg_defaults",
            return_value=["applied system defaults"],
        ) as apply:
            result = run_startup(store=Store())

        self.assertEqual(result, ["applied system defaults"])
        self.assertEqual(
            apply.call_args.args[0],
            {"text/html": "system-browser.desktop"},
        )

    def test_startup_skips_when_system_configuration_is_missing(self):
        context = UserContext(uid=1000, gid=1000, home=Path("/home/test"))

        class Store:
            def load_system(self):
                return empty_system_config(), False

            def load_preferences(self, _context):
                return empty_preferences(), False

        with patch("n0ct_setup.startup.current_user_context", return_value=context), patch(
            "n0ct_setup.startup.apply_xdg_defaults",
        ) as apply:
            result = run_startup(store=Store())

        self.assertIn("system configuration is not present", result[0])
        apply.assert_not_called()

if __name__ == "__main__":
    unittest.main()


class KernelDetectionTests(unittest.TestCase):
    def test_reports_installed_profiles_and_running_kernel_owner(self):
        with tempfile.TemporaryDirectory() as temporary:
            module_root = Path(temporary) / "usr/lib/modules"
            zen_dir = module_root / "6.12.5-zen1-1"
            lts_dir = module_root / "6.12.8-lts1-1"
            custom_dir = module_root / "6.12.9-custom1-1"
            zen_dir.mkdir(parents=True)
            lts_dir.mkdir(parents=True)
            custom_dir.mkdir(parents=True)
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                if command == ["pacman", "-Qq"]:
                    return SimpleNamespace(
                        returncode=0,
                        stdout="linux-zen\nlinux-zen-headers\nlinux-lts\ncustom-kernel\n",
                        stderr="",
                    )
                if command == ["pacman", "-Qqo", str(zen_dir)]:
                    return SimpleNamespace(returncode=0, stdout="linux-zen\n", stderr="")
                if command == ["pacman", "-Qqo", str(lts_dir)]:
                    return SimpleNamespace(returncode=0, stdout="linux-lts\n", stderr="")
                if command == ["pacman", "-Qqo", str(custom_dir)]:
                    return SimpleNamespace(returncode=0, stdout="custom-kernel\n", stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr="not owned")

            result = detect_kernels(
                module_root=module_root,
                release=zen_dir.name,
                runner=runner,
            )

            self.assertEqual(result["running_package"], "linux-zen")
            self.assertEqual(
                result["module_releases"],
                ["6.12.5-zen1-1", "6.12.8-lts1-1", "6.12.9-custom1-1"],
            )
            profiles = {item["id"]: item for item in result["profiles"]}
            self.assertTrue(profiles["linux-zen"]["installed"])
            self.assertTrue(profiles["linux-zen"]["headers_installed"])
            self.assertTrue(profiles["linux-zen"]["running"])
            self.assertTrue(profiles["linux-lts"]["installed"])
            self.assertFalse(profiles["linux-lts"]["headers_installed"])
            self.assertEqual(result["additional_installed_kernels"], ["custom-kernel"])
            self.assertFalse(result["side_effects"])
            self.assertEqual(len(calls), 4)

    def test_package_database_unavailable_is_reported_as_partial_inventory(self):
        def unavailable(command, **kwargs):
            return SimpleNamespace(returncode=1, stdout="", stderr="pacman unavailable")

        result = detect_kernels(
            module_root=Path("/path/that/does/not/exist"),
            release="unknown-release",
            runner=unavailable,
        )

        self.assertFalse(result["package_database_available"])
        self.assertIsNone(result["running_package"])
        self.assertTrue(all(not item["installed"] for item in result["profiles"]))
        self.assertFalse(result["side_effects"])


class KernelSelectionTests(unittest.TestCase):
    def test_fresh_install_defaults_to_linux_zen_when_nothing_is_selected(self):
        result = resolve_kernel_selection([], mode="fresh")

        self.assertEqual(result["add"], ["linux-zen"])
        self.assertEqual(result["remove"], [])
        self.assertEqual(result["final"], ["linux-zen"])
        self.assertTrue(result["default_applied"])

    def test_modify_preserves_existing_kernels_without_silent_replacement(self):
        installed = ["linux", "linux-lts", "custom-kernel"]
        result = resolve_kernel_selection(installed, mode="modify")

        self.assertEqual(result["add"], [])
        self.assertEqual(result["remove"], [])
        self.assertEqual(result["final"], installed)
        self.assertFalse(result["default_applied"])

    def test_explicit_changes_keep_other_installed_kernels(self):
        result = resolve_kernel_selection(
            installed=["linux", "linux-zen"],
            add=["linux-lts"],
            remove=["linux"],
            mode="modify",
            running_package="linux",
        )

        self.assertEqual(result["add"], ["linux-lts"])
        self.assertEqual(result["remove"], ["linux"])
        self.assertEqual(result["final"], ["linux-zen", "linux-lts"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("currently running", result["warnings"][0])

    def test_refuses_to_remove_the_last_selected_kernel(self):
        with self.assertRaisesRegex(ValueError, "at least one kernel"):
            resolve_kernel_selection(
                installed=["linux-zen"],
                remove=["linux-zen"],
                mode="modify",
            )

    def test_modify_requires_inventory_when_no_kernel_is_selected(self):
        with self.assertRaisesRegex(ValueError, "at least one kernel"):
            resolve_kernel_selection([], mode="modify")

    def test_rejects_unsupported_kernel_profile_requests(self):
        with self.assertRaisesRegex(ValueError, "unsupported kernel profile"):
            resolve_kernel_selection(add=["linux-custom"], mode="fresh")

