"""Hardware driver compatibility and patch ownership tests."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from n0ct_setup.drivers import detect_driver_cards, driver_patch_changes
from n0ct_setup.patches import packages_from_add_patches


PATCH_ROOT = Path(__file__).resolve().parents[1] / "patches"


def _hardware():
    return {
        "cpu": {
            "vendor_id": "GenuineIntel",
            "brand": "Intel Core i3-1115G4",
            "microcode": "0x2c",
        },
        "pci_devices": [
            {
                "address": "0000:01:00.0",
                "type": "display",
                "vendor_id": "0x10de",
                "vendor": "NVIDIA",
                "product": "GeForce RTX 5090",
                "driver": "nvidia",
                "interfaces": [],
            },
            {
                "address": "0000:00:14.3",
                "type": "network",
                "vendor_id": "0x8086",
                "vendor": "Intel",
                "product": "Wi-Fi 6 AX201",
                "kind": "Wi-Fi adapter",
                "driver": "iwlwifi",
                "interfaces": ["wlan0"],
            },
            {
                "address": "0000:00:1f.3",
                "type": "audio",
                "vendor_id": "0x8086",
                "vendor": "Intel",
                "product": "Smart Sound Technology Audio Controller",
                "driver": "snd_hda_intel",
            },
        ],
        "displays": [
            {"id": "card0-eDP-1", "name": "eDP-1", "product": "Built-in laptop display"}
        ],
        "bluetooth": [
            {"id": "hci0", "name": "Intel Bluetooth", "driver": "btusb", "status": "Running"}
        ],
    }


def _package_runner(command, **kwargs):
    if command == ["pacman", "-Qq"]:
        return SimpleNamespace(
            returncode=0,
            stdout="intel-ucode\nnvidia-open-dkms\nnvidia-utils\n",
            stderr="",
        )
    if command == ["pacman", "-Qu"]:
        return SimpleNamespace(returncode=0, stdout="nvidia-utils 555.1 -> 555.2\n", stderr="")
    return SimpleNamespace(returncode=1, stdout="", stderr="")


class DriverProfileTests(unittest.TestCase):
    def test_cards_only_offer_profiles_compatible_with_detected_vendor(self):
        cards = detect_driver_cards(
            _hardware(),
            runner=_package_runner,
            patches_dir=PATCH_ROOT,
        )
        by_id = {card["id"]: card for card in cards}

        self.assertIn("cpu", by_id)
        self.assertEqual(
            [item["id"] for item in by_id["cpu"]["options"]],
            ["intel-microcode"],
        )

        nvidia = by_id["gpu-0000:01:00.0"]
        self.assertEqual(
            [item["id"] for item in nvidia["options"]],
            ["nvidia-open", "nvidia-proprietary"],
        )
        self.assertEqual(nvidia["selectedId"], "nvidia-open")
        self.assertEqual(nvidia["recommendedId"], "")
        self.assertTrue(nvidia["updatesAvailable"])
        self.assertEqual(nvidia["updatePackages"], ["nvidia-utils"])

        self.assertEqual(by_id["network-0000:00:14.3"]["options"], [])
        self.assertEqual(by_id["audio-0000:00:1f.3"]["options"], [])
        self.assertIn("display-card0-eDP-1", by_id)
        self.assertIn("bluetooth-hci0", by_id)

    def test_switching_nvidia_profiles_resolves_patch_files_not_package_lists(self):
        card_id = "gpu-0000:01:00.0"
        hardware = _hardware()
        patches, final = driver_patch_changes(
            {card_id: "nvidia-proprietary"},
            {"drivers": {card_id: "nvidia-open"}},
            hardware,
            {"nvidia-open-dkms", "nvidia-utils"},
            PATCH_ROOT,
        )

        self.assertEqual(
            patches,
            [
                "drivers/gpu/nvidia-open.remove.yaml",
                "drivers/gpu/nvidia-proprietary.add.yaml",
            ],
        )
        self.assertEqual(final[card_id], "nvidia-proprietary")

    def test_incompatible_driver_profile_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "not compatible"):
            driver_patch_changes(
                {"gpu-0000:01:00.0": "intel-graphics"},
                {},
                _hardware(),
                set(),
                PATCH_ROOT,
            )

    def test_driver_configuration_rejects_unknown_or_non_string_profiles(self):
        from n0ct_setup.validation import empty_system_config, validate_system_config

        system = empty_system_config()
        system["settings"]["drivers"] = {"gpu-0000:01:00.0": "nvidia-open"}
        self.assertEqual(
            validate_system_config(system)["settings"]["drivers"]["gpu-0000:01:00.0"],
            "nvidia-open",
        )

        system["settings"]["drivers"] = {"gpu-0000:01:00.0": ["nvidia-open"]}
        with self.assertRaisesRegex(ValueError, "unsupported driver profile"):
            validate_system_config(system)

    def test_non_package_patch_has_no_package_inventory(self):
        packages = packages_from_add_patches(
            ["environments/gaming/minecraft/minecraft-fabric.add.yaml"],
            patches_dir=PATCH_ROOT,
        )
        self.assertEqual(packages, [])


if __name__ == "__main__":
    unittest.main()
