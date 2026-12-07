"""System locale/timezone persistence and application tests."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from n0ct_setup.locale_settings import (
    apply_locale_settings,
    normalize_locale_settings,
    normalize_timezone,
    read_locale_settings,
    reconcile_locale_settings,
    save_locale_settings,
)
from n0ct_setup.store import ConfigStore


class LocaleSettingsTests(unittest.TestCase):
    def test_normalizes_lc_ctype_and_validates_timezone(self):
        values = normalize_locale_settings({"LANG": "en_IN.UTF-8"})
        self.assertEqual(values, {
            "LANG": "en_IN.UTF-8",
            "LC_CTYPE": "en_IN.UTF-8",
        })
        # Accept legacy saved values but never write LC_ALL to locale.conf.
        self.assertNotIn("LC_ALL", normalize_locale_settings({
            "LANG": "en_IN",
            "LC_ALL": "en_IN",
        }))
        self.assertEqual(
            normalize_locale_settings({"LANG": "en_IN"})["LANG"],
            "en_IN.UTF-8",
        )
        self.assertEqual(normalize_timezone("Asia/Kolkata"), "Asia/Kolkata")
        with self.assertRaisesRegex(ValueError, "timezone"):
            normalize_timezone("../../etc/passwd")
        with self.assertRaisesRegex(ValueError, "LANG"):
            normalize_locale_settings({"LC_TIME": "en_IN.UTF-8"})

    def test_saves_and_reads_locale_timezone_without_overwriting_other_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            system_file = root / "system.json"
            store = ConfigStore(system_file=system_file)
            system = store.load_system()[0]
            system["settings"]["existing_setting"] = "preserve-me"
            store.save_system(system)

            saved = save_locale_settings(
                {
                    "LANG": "en_IN.UTF-8",
                    "LC_NUMERIC": "en_IN.UTF-8",
                    "LC_CTYPE": "en_IN.UTF-8",
                },
                "Asia/Kolkata",
                store=store,
            )
            loaded = read_locale_settings(store)

            self.assertTrue(saved["saved"])
            self.assertEqual(loaded[0]["LANG"], "en_IN.UTF-8")
            self.assertEqual(loaded[0]["LC_CTYPE"], "en_IN.UTF-8")
            self.assertEqual(loaded[1], "Asia/Kolkata")
            self.assertEqual(store.load_system()[0]["settings"]["existing_setting"], "preserve-me")

    def test_apply_generates_utf8_and_sets_timezone_on_target_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "etc").mkdir()
            (root / "etc/locale.gen").write_text(
                "#en_US.UTF-8 UTF-8\n#en_IN UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/default").mkdir()
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\nen_IN UTF-8\n",
                encoding="utf-8",
            )
            zoneinfo = root / "usr/share/zoneinfo/Asia/Kolkata"
            zoneinfo.parent.mkdir(parents=True)
            zoneinfo.write_text("test timezone data", encoding="utf-8")
            system_file = root / "usr/share/N0ctOS/local/data/system.json"
            store = ConfigStore(system_file=system_file)
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                if command == ["locale-gen"]:
                    desired = json.loads(system_file.read_text(encoding="utf-8"))
                    self.assertEqual(
                        desired["settings"]["locale"]["LANG"],
                        "en_IN.UTF-8",
                    )
                    self.assertNotIn("LC_ALL", desired["settings"]["locale"])
                    self.assertEqual(desired["settings"]["timezone"], "Asia/Kolkata")
                    self.assertFalse((root / "etc/locale.conf").exists())
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch("n0ct_setup.locale_settings.require_administrator_caller"):
                result = apply_locale_settings(
                    {"LANG": "en_IN", "LC_ALL": "en_IN"},
                    "Asia/Kolkata",
                    store=store,
                    runner=runner,
                    root=root,
                )

            self.assertTrue(result["applied"])
            self.assertEqual(calls, [["locale-gen"]])
            locale_conf = (root / "etc/locale.conf").read_text(encoding="utf-8")
            self.assertIn("LANG=en_IN.UTF-8", locale_conf)
            self.assertIn("LC_CTYPE=en_IN.UTF-8", locale_conf)
            self.assertNotIn("LC_ALL=", locale_conf)
            active_locale_gen = [
                line.strip()
                for line in (root / "etc/locale.gen").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            self.assertIn("en_IN UTF-8", active_locale_gen)
            self.assertNotIn("en_IN.UTF-8 UTF-8", active_locale_gen)
            self.assertEqual((root / "etc/timezone").read_text(encoding="utf-8"), "Asia/Kolkata\n")
            self.assertTrue((root / "etc/localtime").is_symlink())
            saved = json.loads(system_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["settings"]["timezone"], "Asia/Kolkata")
            self.assertEqual(saved["settings"]["locale"]["LC_CTYPE"], "en_IN.UTF-8")
            self.assertNotIn("LC_ALL", saved["settings"]["locale"])

    def test_apply_saves_system_json_before_locale_generation_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "etc").mkdir()
            (root / "etc/locale.gen").write_text("#en_US.UTF-8 UTF-8\n", encoding="utf-8")
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\n",
                encoding="utf-8",
            )
            (root / "usr/share/zoneinfo/Asia").mkdir(parents=True)
            (root / "usr/share/zoneinfo/Asia/Kolkata").write_text("zone", encoding="utf-8")
            store = ConfigStore(system_file=root / "usr/share/N0ctOS/local/data/system.json")
            with patch("n0ct_setup.locale_settings.require_administrator_caller"):
                with self.assertRaisesRegex(RuntimeError, "locale-gen failed"):
                    apply_locale_settings(
                        {"LANG": "en_US.UTF-8"},
                        "Asia/Kolkata",
                        store=store,
                        runner=lambda command, **kwargs: SimpleNamespace(
                            returncode=1, stdout="", stderr="locale-gen failed"
                        ),
                        root=root,
                    )
            self.assertTrue(store.system_file.exists())
            saved = json.loads(store.system_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["settings"]["locale"]["LANG"], "en_US.UTF-8")
            self.assertEqual(saved["settings"]["locale"]["LC_CTYPE"], "en_US.UTF-8")
            self.assertEqual(saved["settings"]["timezone"], "Asia/Kolkata")
            self.assertFalse((root / "etc/locale.conf").exists())

    def test_reconcile_returns_without_generating_when_system_matches_system_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "etc").mkdir()
            (root / "etc/locale.gen").write_text(
                "en_US.UTF-8 UTF-8\nen_IN UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/locale.conf").write_text(
                "LANG=en_IN.UTF-8\nLC_CTYPE=en_IN.UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/timezone").write_text("Asia/Kolkata\n", encoding="utf-8")
            (root / "etc/localtime").symlink_to(
                "/usr/share/zoneinfo/Asia/Kolkata"
            )
            system_file = root / "usr/share/N0ctOS/local/data/system.json"
            store = ConfigStore(system_file=system_file)
            save_locale_settings(
                {"LANG": "en_IN"},
                "Asia/Kolkata",
                store=store,
            )
            # Simulate a legacy system.json created before UTF-8 alias
            # normalization and before LC_ALL was removed from persistence.
            legacy = json.loads(system_file.read_text(encoding="utf-8"))
            legacy["settings"]["locale"] = {
                "LANG": "en_IN",
                "LC_CTYPE": "en_IN",
                "LC_ALL": "en_IN",
            }
            system_file.write_text(json.dumps(legacy), encoding="utf-8")
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                if command == ["locale", "-a"]:
                    return SimpleNamespace(
                        returncode=0,
                        stdout="C\nC.utf8\nen_US.utf8\nen_IN.utf8\n",
                        stderr="",
                    )
                raise AssertionError(f"Unexpected command: {command}")

            with patch("n0ct_setup.locale_settings.require_administrator_caller"):
                result = reconcile_locale_settings(store=store, runner=runner, root=root)

            self.assertTrue(result["synchronized"])
            self.assertFalse(result["repaired"])
            self.assertEqual(calls, [["locale", "-a"]])
            canonical = json.loads(system_file.read_text(encoding="utf-8"))
            self.assertEqual(canonical["settings"]["locale"]["LANG"], "en_IN.UTF-8")
            self.assertNotIn("LC_ALL", canonical["settings"]["locale"])

            # A second healthy initialization verifies again without rewriting
            # the already-canonical desired-state file.
            saves = []
            original_save = store.save_system

            def count_saves(value):
                saves.append(value)
                return original_save(value)

            store.save_system = count_saves
            calls.clear()
            with patch("n0ct_setup.locale_settings.require_administrator_caller"):
                second = reconcile_locale_settings(store=store, runner=runner, root=root)
            self.assertTrue(second["synchronized"])
            self.assertFalse(second["repaired"])
            self.assertEqual(calls, [["locale", "-a"]])
            self.assertEqual(saves, [])

    def test_reconcile_repairs_locale_gen_locale_conf_and_timezone_from_system_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "etc").mkdir()
            (root / "etc/locale.gen").write_text(
                "#en_US.UTF-8 UTF-8\n#en_IN UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/locale.conf").write_text(
                "LANG=en_IN\nLC_CTYPE=en_IN\nLC_ALL=en_IN\n",
                encoding="utf-8",
            )
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\nen_IN UTF-8\n",
                encoding="utf-8",
            )
            zoneinfo = root / "usr/share/zoneinfo/Asia/Kolkata"
            zoneinfo.parent.mkdir(parents=True)
            zoneinfo.write_text("timezone", encoding="utf-8")
            (root / "etc/timezone").write_text("Etc/UTC\n", encoding="utf-8")
            (root / "etc/localtime").symlink_to(
                "/usr/share/zoneinfo/Etc/UTC"
            )
            system_file = root / "usr/share/N0ctOS/local/data/system.json"
            store = ConfigStore(system_file=system_file)
            save_locale_settings(
                {"LANG": "en_IN", "LC_ALL": "en_IN"},
                "Asia/Kolkata",
                store=store,
            )
            calls = []

            def runner(command, **kwargs):
                calls.append(command)
                if command == ["locale", "-a"]:
                    return SimpleNamespace(returncode=0, stdout="C\n", stderr="")
                if command == ["locale-gen"]:
                    desired = json.loads(system_file.read_text(encoding="utf-8"))
                    self.assertEqual(
                        desired["settings"]["locale"]["LANG"],
                        "en_IN.UTF-8",
                    )
                    self.assertNotIn("LC_ALL", desired["settings"]["locale"])
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                raise AssertionError(f"Unexpected command: {command}")

            with patch("n0ct_setup.locale_settings.require_administrator_caller"):
                result = reconcile_locale_settings(store=store, runner=runner, root=root)

            self.assertTrue(result["synchronized"])
            self.assertTrue(result["repaired"])
            self.assertIn("/etc/locale.conf: LANG differs", result["mismatches"])
            self.assertIn("/etc/locale.conf: unexpected LC_ALL is present", result["mismatches"])
            self.assertEqual(calls, [["locale", "-a"], ["locale-gen"]])
            locale_conf = (root / "etc/locale.conf").read_text(encoding="utf-8")
            self.assertIn("LANG=en_IN.UTF-8", locale_conf)
            self.assertNotIn("LC_ALL=", locale_conf)
            active_gen = [
                line.strip()
                for line in (root / "etc/locale.gen").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            self.assertIn("en_IN UTF-8", active_gen)
            self.assertEqual((root / "etc/timezone").read_text(encoding="utf-8"), "Asia/Kolkata\n")
            self.assertTrue((root / "etc/localtime").is_symlink())

if __name__ == "__main__":
    unittest.main()
