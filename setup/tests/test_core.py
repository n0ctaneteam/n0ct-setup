import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from n0ct_setup.catalog import export_catalog
from n0ct_setup.hardware import detect_hardware
from n0ct_setup.paths import preferences_path
from n0ct_setup.store import ConfigStore
from n0ct_setup.users import list_accessible_accounts, resolve_user_context
from n0ct_setup.validation import (
    empty_preferences,
    empty_system_config,
    validate_preferences,
    validate_system_config,
    validate_template,
)
from n0ct_setup.xdg import apply_xdg_defaults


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


class ValidationTests(unittest.TestCase):
    def test_empty_system_configuration_is_valid(self):
        self.assertEqual(validate_system_config(empty_system_config())["schema_version"], 1)

    def test_empty_preferences_are_valid(self):
        self.assertEqual(validate_preferences(empty_preferences())["xdg_defaults"], {})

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
        self.assertEqual(sequence.count("n0ctosusers"), 2)
        self.assertIn("- n0ctosusers", sequence)

    def test_install_profile_retains_partition_and_bootloader_steps(self):
        root = Path(__file__).resolve().parents[2]
        profile = (root / "configs/install/settings.conf").read_text(encoding="utf-8")
        self.assertIn("- partition", profile)
        self.assertIn("- bootloader", profile)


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

    def test_skips_missing_desktop_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch("n0ct_setup.xdg.shutil.which", return_value="/usr/bin/xdg-mime"):
                result = apply_xdg_defaults(
                    {"text/html": "missing.desktop"},
                    Path(temporary),
                    runner=lambda *args, **kwargs: self.fail("must not run"),
                )
            self.assertIn("skipped", result[0])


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


if __name__ == "__main__":
    unittest.main()
