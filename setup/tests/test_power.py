import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

from n0ct_setup.power import apply_power_settings, detect_power


class PowerInventoryTests(unittest.TestCase):
    def _battery(self, root):
        battery = root / "class" / "power_supply" / "BAT0"
        battery.mkdir(parents=True)
        values = {
            "type": "Battery", "scope": "System", "manufacturer": "Lenovo",
            "model_name": "L20M3PF0", "capacity": "74", "status": "Discharging",
            "charge_control_start_threshold": "20", "charge_control_end_threshold": "90",
        }
        for name, value in values.items():
            (battery / name).write_text(value)
        return battery

    def _cpu(self, root):
        policy = root / "devices" / "system" / "cpu" / "cpufreq" / "policy0"
        policy.mkdir(parents=True)
        values = {
            "scaling_available_governors": "powersave performance schedutil",
            "scaling_governor": "schedutil",
            "energy_performance_preference": "balance_performance",
            "energy_performance_available_preferences": "default performance balance_performance balance_power power",
            "scaling_min_freq": "400000", "scaling_max_freq": "4200000",
            "cpuinfo_min_freq": "400000", "cpuinfo_max_freq": "4200000",
        }
        for name, value in values.items():
            (policy / name).write_text(value)
        return policy

    @staticmethod
    def _runner(command, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="not available")

    def test_detects_bluetooth_accessory_battery_from_bluez(self):
        def runner(command, **kwargs):
            if command[:3] == ["busctl", "--system", "tree"]:
                return SimpleNamespace(
                    returncode=0,
                    stdout="└─ /org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF\\n",
                    stderr="",
                )
            if command[-2:] == ["org.bluez.Battery1", "Percentage"]:
                return SimpleNamespace(returncode=0, stdout="y 83\\n", stderr="")
            if command[-2:] == ["org.bluez.Device1", "Alias"]:
                return SimpleNamespace(returncode=0, stdout='s "Wireless Earbuds"\\n', stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="not available")

        with tempfile.TemporaryDirectory() as temporary:
            result = detect_power(sys_root=Path(temporary), runner=runner)

        accessory = next(item for item in result["batteries"] if item["source"] == "bluez")
        self.assertEqual(accessory["name"], "Wireless Earbuds")
        self.assertEqual(accessory["percentage"], 83)
        self.assertEqual(accessory["kind"], "accessory")
        self.assertFalse(accessory["internal"])

    def test_detects_sysfs_battery_thresholds_and_cpu_policies(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self._battery(root)
            self._cpu(root)
            result = detect_power(sys_root=root, runner=self._runner)

        battery = result["batteries"][0]
        self.assertEqual(battery["id"], "BAT0")
        self.assertTrue(battery["threshold_supported"])
        self.assertEqual(battery["threshold_start"], 20)
        self.assertEqual(battery["threshold_end"], 90)
        self.assertTrue(result["cpu"]["available"])
        self.assertIn("schedutil", result["cpu"]["governors"])
        self.assertEqual(result["controller"], "sysfs")
        self.assertFalse(result["side_effects"])

    def test_applies_charge_range_to_supported_battery(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            result = apply_power_settings(
                {"battery_ranges": {"BAT0": {"start": 25, "end": 85}}},
                sys_root=root, runner=self._runner
            )
            self.assertEqual((battery / "charge_control_start_threshold").read_text(), "25\n")
            self.assertEqual((battery / "charge_control_end_threshold").read_text(), "85\n")
            self.assertTrue(result["applied"])

    def test_read_only_threshold_files_are_not_advertised_as_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            (battery / "charge_control_start_threshold").chmod(0o444)
            (battery / "charge_control_end_threshold").chmod(0o444)

            result = detect_power(sys_root=root, runner=self._runner)

        self.assertFalse(result["batteries"][0]["threshold_supported"])

    def test_read_only_charge_type_is_not_advertised_as_a_toggle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            (battery / "charge_control_start_threshold").unlink()
            (battery / "charge_control_end_threshold").unlink()
            (battery / "charge_types").write_text("[Standard] Long_Life")
            active_type = battery / "charge_type"
            active_type.write_text("[Standard] Long_Life")
            active_type.chmod(0o444)

            result = detect_power(sys_root=root, runner=self._runner)

        self.assertFalse(result["batteries"][0]["conservation_supported"])

    def test_detects_legacy_lenovo_conservation_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            (battery / "charge_control_start_threshold").unlink()
            (battery / "charge_control_end_threshold").unlink()
            device = root / "bus" / "platform" / "devices" / "VPC2004:00"
            device.mkdir(parents=True)
            (device / "conservation_mode").write_text("1")

            result = detect_power(sys_root=root, runner=self._runner)

        self.assertFalse(result["batteries"][0]["threshold_supported"])
        self.assertTrue(result["batteries"][0]["conservation_supported"])
        self.assertTrue(result["batteries"][0]["conservation_enabled"])
        self.assertEqual(result["batteries"][0]["conservation_control"], "conservation_mode")

    def test_applies_legacy_lenovo_conservation_toggle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            (battery / "charge_control_start_threshold").unlink()
            (battery / "charge_control_end_threshold").unlink()
            device = root / "bus" / "platform" / "devices" / "VPC2004:00"
            device.mkdir(parents=True)
            mode = device / "conservation_mode"
            mode.write_text("0")

            result = apply_power_settings(
                {"battery_conservation": {"BAT0": True}},
                sys_root=root,
                runner=self._runner,
            )
            self.assertEqual(mode.read_text().strip(), "1")
            self.assertEqual(result["conservation_count"], 1)

    def test_detects_and_applies_standard_long_life_charge_type(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            (battery / "charge_control_start_threshold").unlink()
            (battery / "charge_control_end_threshold").unlink()
            types = battery / "charge_types"
            types.write_text("[Standard] Long_Life")
            active_type = battery / "charge_type"
            active_type.write_text("[Standard] Long_Life")

            detected = detect_power(sys_root=root, runner=self._runner)
            self.assertTrue(detected["batteries"][0]["conservation_supported"])
            self.assertFalse(detected["batteries"][0]["conservation_enabled"])

            apply_power_settings(
                {"battery_conservation": {"BAT0": True}},
                sys_root=root,
                runner=self._runner,
            )
            self.assertEqual(active_type.read_text().strip(), "Long_Life")
    def test_invalid_charge_range_is_rejected_without_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            battery = self._battery(root)
            with self.assertRaisesRegex(ValueError, "start < end"):
                apply_power_settings(
                    {"battery_ranges": {"BAT0": {"start": 90, "end": 20}}},
                    sys_root=root, runner=self._runner
                )
            self.assertEqual((battery / "charge_control_start_threshold").read_text(), "20")
            self.assertEqual((battery / "charge_control_end_threshold").read_text(), "90")


if __name__ == "__main__":
    unittest.main()
