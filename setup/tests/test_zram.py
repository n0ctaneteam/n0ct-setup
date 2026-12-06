import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from n0ct_setup.engine import apply_template
from n0ct_setup.validation import empty_system_config

from n0ct_setup.zram import (
    apply_zram_settings,
    detect_zram,
    normalize_zram_settings,
    render_zram_generator_config,
)


class ZramSettingsTests(unittest.TestCase):
    def test_recommended_uses_generator_default_algorithm_and_auto_size(self):
        config = render_zram_generator_config({})
        self.assertIn("zram-size = min(ram / 2, 4096)", config)
        self.assertIn("swap-priority = 100", config)
        self.assertNotIn("compression-algorithm", config)

    def test_presets_select_expected_compression(self):
        self.assertIn(
            "compression-algorithm = lz4",
            render_zram_generator_config({"preset": "low_cpu"}),
        )
        self.assertIn(
            "compression-algorithm = zstd",
            render_zram_generator_config({"preset": "more_compression"}),
        )

    def test_custom_size_is_rendered(self):
        settings = normalize_zram_settings({
            "preset": "custom",
            "size_mode": "percent",
            "size_percent": 75,
            "compression_algorithm": "lz4",
        })
        config = render_zram_generator_config(settings)
        self.assertIn("zram-size = ram * 75 / 100", config)
        self.assertIn("compression-algorithm = lz4", config)

    def test_rejects_unsupported_values(self):
        with self.assertRaisesRegex(ValueError, "preset"):
            normalize_zram_settings({"preset": "turbo"})
        with self.assertRaisesRegex(ValueError, "size_percent"):
            normalize_zram_settings({"preset": "custom", "size_percent": 101})
        with self.assertRaisesRegex(ValueError, "compression"):
            normalize_zram_settings({"preset": "custom", "compression_algorithm": "deflate"})


class ZramInventoryTests(unittest.TestCase):
    def test_detect_reports_runtime_stats_swaps_and_zswap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            zram = root / "sys/block/zram0"
            zram.mkdir(parents=True)
            (zram / "disksize").write_text(str(4 * 1024 * 1024 * 1024))
            (zram / "mm_stat").write_text("1073741824 536870912 600000000 0 0 0 0 0 0")
            (zram / "comp_algorithm").write_text("lzo [lz4] zstd")
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text(
                "Filename Type Size Used Priority\n"
                "/dev/zram0 partition 4194304 2048 100\n"
                "/dev/sda2 partition 2097152 0 -2\n"
            )
            (root / "proc/sys/vm").mkdir(parents=True)
            (root / "proc/sys/vm/swappiness").write_text("60")
            (root / "sys/module/zswap/parameters").mkdir(parents=True)
            (root / "sys/module/zswap/parameters/enabled").write_text("Y")
            (root / "sys/power").mkdir(parents=True)
            (root / "sys/power/state").write_text("freeze mem disk")
            result = detect_zram(root=root)

        self.assertTrue(result["active_zram"])
        self.assertTrue(result["zswap_enabled"])
        self.assertEqual(result["swappiness"], 60)
        self.assertTrue(result["hibernation_supported"])
        self.assertEqual(result["devices"][0]["algorithm"], "lz4")
        self.assertEqual(result["supported_algorithms"], ["lzo", "lz4", "zstd"])
        self.assertEqual(result["devices"][0]["original_mib"], 1024.0)
        self.assertEqual(len(result["swap_devices"]), 2)

    def test_detect_reads_supported_algorithms_from_kernel_config_without_zram_device(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / "proc/sys/kernel/osrelease"
            release.parent.mkdir(parents=True)
            release.write_text("n0ct-test")
            config = root / "boot/config-n0ct-test"
            config.parent.mkdir(parents=True)
            config.write_text(
                "CONFIG_ZRAM_BACKEND_LZ4=y\n"
                "CONFIG_ZRAM_BACKEND_ZSTD=y\n"
                "CONFIG_ZRAM_BACKEND_LZO=y\n"
            )
            result = detect_zram(root=root)

        self.assertEqual(
            result["supported_algorithms"],
            ["lz4", "zstd", "lzo", "lzo-rle"],
        )

    def test_detect_reads_generator_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "etc/systemd/zram-generator.conf.d/90-n0ctos.conf"
            config.parent.mkdir(parents=True)
            config.write_text(
                "[zram0]\n"
                "zram-size = ram * 75 / 100\n"
                "compression-algorithm = lz4\n"
                "swap-priority = 120\n"
            )
            result = detect_zram(root=root)
        self.assertTrue(result["configured"])
        self.assertEqual(result["settings"]["preset"], "custom")
        self.assertEqual(result["settings"]["compression_algorithm"], "lz4")
        self.assertEqual(result["settings"]["size_mode"], "percent")
        self.assertEqual(result["settings"]["size_percent"], 75)
        self.assertEqual(result["settings"]["swap_priority"], 120)


class ZramEnginePersistenceTests(unittest.TestCase):
    def test_zram_settings_are_saved_without_transient_apply_now_flag(self):
        class Store:
            def __init__(self):
                self.value = empty_system_config()

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        store = Store()
        operations = []
        original_save_system = store.save_system

        def save_system(value):
            operations.append("save_system")
            original_save_system(value)

        store.save_system = save_system
        template = {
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
                    }
                },
            },
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.dispatch_explicit_batch"
        ), patch(
            "n0ct_setup.engine.apply_zram_settings",
            side_effect=lambda *args, **kwargs: (
                operations.append("apply_zram"),
                {
                    "configured": True,
                    "runtime_applied": False,
                    "reboot_required": True,
                    "reason": "deferred",
                },
            )[1],
        ) as apply_runtime:
            result = apply_template(template, store=store)

        self.assertLess(operations.index("apply_zram"), operations.index("save_system"))
        persisted = store.value["settings"]["zram"]
        self.assertNotIn("_apply_now", persisted)
        self.assertEqual(persisted["preset"], "recommended")
        self.assertEqual(store.value["installed"]["zram"], ["enabled"])
        self.assertTrue(apply_runtime.call_args.kwargs["enabled"])
        self.assertTrue(apply_runtime.call_args.kwargs["apply_now"])
        self.assertNotIn("_apply_now", result["system_settings"]["zram"])
        self.assertEqual(result["zram_runtime"]["reason"], "deferred")


class ZramEnginePersistenceTests(unittest.TestCase):
    def test_addition_persists_zram_settings_and_consumes_runtime_flag(self):
        class Store:
            def __init__(self):
                self.value = empty_system_config()

            def load_system(self):
                return self.value, True

            def save_system(self, value):
                self.value = value

        store = Store()
        template = {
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
                    }
                },
            },
            "preferences": {},
        }
        with patch("n0ct_setup.engine.require_administrator_caller"), patch(
            "n0ct_setup.engine.dispatch_explicit_batch"
        ), patch(
            "n0ct_setup.engine.apply_zram_settings",
            return_value={
                "configured": True,
                "runtime_applied": False,
                "reboot_required": True,
                "reason": "deferred",
            },
        ) as apply_runtime:
            result = apply_template(template, store=store)

        persisted = store.value["settings"]["zram"]
        self.assertNotIn("_apply_now", persisted)
        self.assertEqual(persisted["preset"], "recommended")
        self.assertEqual(store.value["installed"]["zram"], ["enabled"])
        self.assertTrue(apply_runtime.call_args.kwargs["enabled"])
        self.assertTrue(apply_runtime.call_args.kwargs["apply_now"])
        self.assertNotIn("_apply_now", result["system_settings"]["zram"])
        self.assertEqual(result["zram_runtime"]["reason"], "deferred")


class ZramApplyTests(unittest.TestCase):
    def test_deferred_apply_writes_config_without_touching_systemd(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings({}, enabled=True, root=root, runner=runner)
            config = root / "etc/systemd/zram-generator.conf.d/90-n0ctos.conf"
            self.assertTrue(config.is_file())
            self.assertFalse(any(command[0] == "systemctl" for command in calls))
        self.assertTrue(result["reboot_required"])
        self.assertFalse(result["runtime_applied"])

    def test_apply_now_never_stops_an_active_zram_swap(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text(
                "Filename Type Size Used Priority\n/dev/zram0 partition 4194304 1024 100\n"
            )
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings(
                {"preset": "low_cpu"}, enabled=True, apply_now=True, root=root, runner=runner,
            )
        self.assertFalse(result["runtime_applied"])
        self.assertTrue(result["reboot_required"])
        self.assertIn("left untouched", result["reason"])
        self.assertFalse(any(command[0] == "systemctl" for command in calls))

    def test_apply_now_defers_when_an_unused_zram_device_already_exists(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            device = root / "sys/block/zram0"
            device.mkdir(parents=True)
            (device / "disksize").write_text("0")
            (device / "comp_algorithm").write_text("lzo [lz4] zstd")
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text("Filename Type Size Used Priority\\n")
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings(
                {}, enabled=True, apply_now=True, root=root, runner=runner,
            )

        self.assertFalse(result["runtime_applied"])
        self.assertTrue(result["reboot_required"])
        self.assertIn("block device already exists", result["reason"])
        self.assertFalse(any(command[0] == "systemctl" for command in calls))

    def test_apply_now_starts_device_only_when_no_zram_swap_is_active(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text("Filename Type Size Used Priority\n")
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings({}, enabled=True, apply_now=True, root=root, runner=runner)
        self.assertTrue(result["runtime_applied"])
        self.assertEqual(calls, [
            ["pacman", "-Qq", "zram-generator"],
            ["systemctl", "daemon-reload"],
            ["systemctl", "start", "dev-zram0.swap"],
        ])

    def test_disabling_inactive_device_stops_only_the_generated_unit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text("Filename Type Size Used Priority\n")
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings({}, enabled=False, apply_now=True, root=root, runner=runner)

        self.assertTrue(result["runtime_applied"])
        self.assertEqual(calls, [
            ["pacman", "-Qq", "zram-generator"],
            ["systemctl", "is-active", "--quiet", "dev-zram0.swap"],
            ["systemctl", "stop", "dev-zram0.swap"],
            ["systemctl", "daemon-reload"],
        ])

    def test_disabling_active_device_removes_config_but_does_not_swapoff(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "etc/systemd/zram-generator.conf.d/90-n0ctos.conf"
            config.parent.mkdir(parents=True)
            config.write_text("[zram0]\n")
            (root / "proc").mkdir(parents=True)
            (root / "proc/swaps").write_text(
                "Filename Type Size Used Priority\n/dev/zram0 partition 4194304 1024 100\n"
            )
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            result = apply_zram_settings({}, enabled=False, apply_now=True, root=root, runner=runner)
            self.assertFalse(config.exists())
        self.assertTrue(result["reboot_required"])
        self.assertFalse(result["runtime_applied"])
        self.assertFalse(any(command[0] == "systemctl" for command in calls))


if __name__ == "__main__":
    unittest.main()
