from pathlib import Path
import unittest


class DesktopLauncherTests(unittest.TestCase):
    def test_desktop_entry_points_to_the_installed_launcher_wrapper(self):
        root = Path(__file__).resolve().parents[2]
        desktop = (root / "calamares.desktop").read_text(encoding="utf-8")
        self.assertIn("TryExec=/usr/bin/n0ct-setup-ui", desktop)
        self.assertIn("Exec=/usr/bin/n0ct-setup-ui", desktop)

    def test_cmake_installs_the_wrapper_and_the_polkit_binary_paths_match(self):
        root = Path(__file__).resolve().parents[2]
        setup_cmake = (root / "setup/CMakeLists.txt").read_text(encoding="utf-8")
        gui_cmake = (root / "src/calamares/CMakeLists.txt").read_text(encoding="utf-8")
        launcher = (root / "packaging/arch/n0ct-setup-ui").read_text(encoding="utf-8")
        policy = (root / "io.calamares.calamares.policy").read_text(encoding="utf-8")

        self.assertIn("../packaging/arch/n0ct-setup-ui", setup_cmake)
        self.assertIn('DESTINATION "${CMAKE_INSTALL_BINDIR}"', setup_cmake)
        self.assertIn('RUNTIME DESTINATION ${CMAKE_INSTALL_LIBDIR}/n0ct-setup', gui_cmake)
        self.assertIn("UI=/usr/lib/n0ct-setup/n0ct-setup-ui", launcher)
        self.assertIn("/usr/lib/n0ct-setup/n0ct-setup-ui", policy)


if __name__ == "__main__":
    unittest.main()
