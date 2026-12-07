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

    def test_apply_does_not_persist_when_locale_generation_fails(self):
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
            self.assertFalse(store.system_file.exists())


if __name__ == "__main__":
    unittest.main()
