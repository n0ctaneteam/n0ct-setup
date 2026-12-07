"""Calamares locale-generation regression tests."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "src/modules/localecfg/main.py"


def load_localecfg():
    fake_libcalamares = ModuleType("libcalamares")
    fake_libcalamares.utils = SimpleNamespace(
        gettext_path=lambda: "",
        gettext_languages=lambda: [],
        target_env_call=lambda command: 0,
        debug=lambda message: None,
        warning=lambda message: None,
    )
    fake_libcalamares.globalstorage = SimpleNamespace(value=lambda key: None)
    sys.modules["libcalamares"] = fake_libcalamares

    spec = importlib.util.spec_from_file_location("n0ctos_test_localecfg", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, fake_libcalamares


class LocalecfgTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module, cls.libcalamares = load_localecfg()

    def test_missing_target_locale_gen_uses_canonical_bare_locale_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            supported = root / "usr/share/i18n/SUPPORTED"
            supported.parent.mkdir(parents=True)
            supported.write_text(
                "en_US.UTF-8 UTF-8\n"
                "en_IN UTF-8\n",
                encoding="utf-8",
            )
            locale_gen = root / "etc/locale.gen"

            missing = self.module.rewrite_locale_gen(
                locale_gen,
                locale_gen,
                {"LANG": "en_IN.UTF-8", "LC_NUMERIC": "en_IN.UTF-8"},
                supported_filename=supported,
            )

            generated = locale_gen.read_text(encoding="utf-8")
            self.assertEqual(missing, [])
            self.assertIn("en_US.UTF-8 UTF-8", generated)
            self.assertIn("en_IN UTF-8", generated)
            self.assertNotIn("en_IN.UTF-8 UTF-8", generated)

    def test_existing_commented_bare_entries_are_enabled_without_duplicates(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            locale_gen = root / "locale.gen"
            supported = root / "SUPPORTED"
            locale_gen.write_text(
                "#en_US.UTF-8 UTF-8\n"
                "#en_GB UTF-8\n"
                "de_DE.UTF-8 UTF-8\n",
                encoding="utf-8",
            )
            supported.write_text(
                "en_US.UTF-8 UTF-8\n"
                "en_GB UTF-8\n",
                encoding="utf-8",
            )

            self.module.rewrite_locale_gen(
                locale_gen,
                locale_gen,
                {"LANG": "en_GB.UTF-8"},
                supported_filename=supported,
            )

            generated = locale_gen.read_text(encoding="utf-8")
            active = [
                line.strip()
                for line in generated.splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ]
            self.assertEqual(active.count("en_US.UTF-8 UTF-8"), 1)
            self.assertEqual(active.count("en_GB UTF-8"), 1)
            self.assertNotIn("en_GB.UTF-8 UTF-8", active)
            self.assertIn("de_DE.UTF-8 UTF-8", active)

    def test_run_generates_utf8_env_names_from_bare_locale_gen_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\n"
                "en_IN UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/default").mkdir(parents=True)

            locale_conf = {
                "LANG": "en_IN",
                "LC_NUMERIC": "en_IN",
                "LC_ALL": "en_IN",
            }
            values = {
                "localeConf": locale_conf,
                "rootMountPoint": str(root),
            }
            self.libcalamares.globalstorage.value = lambda key: values.get(key)
            calls = []
            saved_path = root / "usr/share/N0ctOS/local/data/system.json"

            def target_env_call(command):
                calls.append(command)
                saved = json.loads(saved_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["settings"]["locale"]["LANG"], "en_IN.UTF-8")
                self.assertNotIn("LC_ALL", saved["settings"]["locale"])
                self.assertFalse((root / "etc/locale.conf").exists())
                return 0

            self.libcalamares.utils.target_env_call = target_env_call

            result = self.module.run()

            self.assertIsNone(result)
            self.assertEqual(calls, [["locale-gen"]])
            written = (root / "etc/locale.conf").read_text(encoding="utf-8")
            self.assertIn("LANG=en_IN.UTF-8", written)
            self.assertIn("LC_CTYPE=en_IN.UTF-8", written)
            self.assertNotIn("LC_ALL=", written)

            generated_locale_gen = (root / "etc/locale.gen").read_text(encoding="utf-8")
            self.assertIn("en_US.UTF-8 UTF-8", generated_locale_gen)
            self.assertIn("en_IN UTF-8", generated_locale_gen)
            self.assertNotIn("en_IN.UTF-8 UTF-8", generated_locale_gen)

            saved = json.loads(saved_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["settings"]["locale"]["LANG"], "en_IN.UTF-8")
            self.assertEqual(saved["settings"]["locale"]["LC_CTYPE"], "en_IN.UTF-8")
            self.assertNotIn("LC_ALL", saved["settings"]["locale"])
            self.assertEqual(saved["settings"]["timezone"], "Asia/Kolkata")

    def test_missing_selected_locale_is_saved_then_fails_before_locale_gen(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc/default").mkdir(parents=True)
            values = {
                "localeConf": {"LANG": "en_IN"},
                "rootMountPoint": str(root),
                "locationRegion": "Asia",
                "locationZone": "Kolkata",
            }
            self.libcalamares.globalstorage.value = lambda key: values.get(key)
            calls = []
            self.libcalamares.utils.target_env_call = (
                lambda command: calls.append(command) or 0
            )

            result = self.module.run()

            self.assertIsInstance(result, tuple)
            self.assertIn("not available", result[1])
            self.assertEqual(calls, [])
            saved_path = root / "usr/share/N0ctOS/local/data/system.json"
            self.assertTrue(saved_path.exists())
            saved = json.loads(saved_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["settings"]["locale"]["LANG"], "en_IN.UTF-8")
            self.assertEqual(saved["settings"]["timezone"], "Asia/Kolkata")
            self.assertFalse((root / "etc/locale.conf").exists())

    def test_locale_generation_failure_stops_before_writing_locale_conf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "usr/share/i18n").mkdir(parents=True)
            (root / "usr/share/i18n/SUPPORTED").write_text(
                "en_US.UTF-8 UTF-8\n",
                encoding="utf-8",
            )
            (root / "etc").mkdir()

            values = {
                "localeConf": {"LANG": "en_US.UTF-8"},
                "rootMountPoint": str(root),
            }
            self.libcalamares.globalstorage.value = lambda key: values.get(key)
            self.libcalamares.utils.target_env_call = lambda command: 1

            result = self.module.run()

            self.assertIsInstance(result, tuple)
            self.assertIn("Locale generation failed", result[0])
            self.assertFalse((root / "etc/locale.conf").exists())
            saved_path = root / "usr/share/N0ctOS/local/data/system.json"
            self.assertTrue(saved_path.exists())
            saved = json.loads(saved_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["settings"]["locale"]["LANG"], "en_US.UTF-8")

    def test_missing_required_utf8_locale_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            supported = root / "SUPPORTED"
            supported.write_text("en_GB UTF-8\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "en_US.UTF-8"):
                self.module.rewrite_locale_gen(
                    root / "locale.gen",
                    root / "locale.gen",
                    {"LANG": "en_GB.UTF-8"},
                    supported_filename=supported,
                )


if __name__ == "__main__":
    unittest.main()
