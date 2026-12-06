"""Environment catalogue and n0ct-patch file contract tests."""
from pathlib import Path
import unittest

import yaml

from n0ct_setup.catalog import export_catalog
from n0ct_setup.patches import packages_from_add_patches


SETUP_ROOT = Path(__file__).resolve().parents[1]
PATCH_ROOT = SETUP_ROOT / "patches"


class EnvironmentPatchTests(unittest.TestCase):
    def test_every_environment_component_has_add_and_remove_patch_files(self):
        catalog = export_catalog()
        options = catalog["domains"]["environments"]["options"]
        self.assertGreater(len(options), 0)

        for option_id, option in options.items():
            with self.subTest(option=option_id):
                self.assertNotIn("packages", option)
                self.assertNotIn("source", option)
                mapping = option.get("patches", {})
                self.assertEqual(set(mapping), {"add", "remove"})
                for action in ("add", "remove"):
                    self.assertEqual(len(mapping[action]), 1)
                    relative = Path(mapping[action][0])
                    self.assertFalse(relative.is_absolute())
                    self.assertNotIn("..", relative.parts)
                    patch_path = PATCH_ROOT / relative
                    self.assertTrue(patch_path.is_file(), str(patch_path))

                    patch = yaml.safe_load(patch_path.read_text(encoding="utf-8"))
                    self.assertIsInstance(patch, dict)
                    self.assertTrue(set(patch).issubset({
                        "meta", "packages", "pre", "files", "commands", "post"
                    }))
                    meta = patch.get("meta", {})
                    self.assertEqual(meta.get("scope"), "system")
                    self.assertIn("name", meta)
                    self.assertIn("summary", meta)
                    self.assertIs(meta.get("register"), False)

                    if action == "add":
                        derived = packages_from_add_patches(
                            mapping["add"],
                            patches_dir=PATCH_ROOT,
                        )
                        expected = patch.get("packages", {}).get("add", [])
                        self.assertEqual(derived, sorted(set(expected)))

                    if "packages" in patch:
                        self.assertTrue(set(patch["packages"]).issubset({"add", "remove"}))
                        for package_action, package_names in patch["packages"].items():
                            self.assertIsInstance(package_names, list)
                            self.assertTrue(all(isinstance(name, str) and name for name in package_names))
                            self.assertEqual(package_action, action)

                    for section in ("pre", "commands", "post"):
                        for block in patch.get(section, []):
                            self.assertEqual(set(block) - {"id", "run", "timeout", "when"}, set())
                            self.assertTrue(block.get("id"))
                            self.assertTrue(block.get("run"))

                    for operation in patch.get("files", []):
                        self.assertIn(operation.get("op"), {"create", "delete", "append", "replace", "install", "symlink"})

    def test_package_inventory_is_never_duplicated_in_the_catalogue(self):
        catalog = export_catalog()
        for domain_id, domain in catalog["domains"].items():
            for option_id, option in domain.get("options", {}).items():
                with self.subTest(domain=domain_id, option=option_id):
                    self.assertNotIn("packages", option)
                    self.assertNotIn("source", option)

    def test_profile_groups_reference_known_components(self):
        catalog = export_catalog()
        options = catalog["domains"]["environments"]["options"]
        categories = {"gaming", "development", "professional"}
        for profile in catalog["environment_profiles"]:
            with self.subTest(profile=profile["id"]):
                self.assertIn(profile["category"], categories)
                for group in profile["groups"]:
                    for component_id in group["components"]:
                        self.assertIn(component_id, options)
                for setting in profile.get("settings", []):
                    self.assertIn(setting.get("type"), {"boolean", "choice"})

    def test_roblox_is_not_part_of_the_starter_catalogue(self):
        catalog = export_catalog()
        labels = {
            item.get("label", "").casefold()
            for item in catalog["domains"]["environments"]["options"].values()
        }
        self.assertFalse(any("roblox" in label or "sober" in label or "vinegar" in label for label in labels))
