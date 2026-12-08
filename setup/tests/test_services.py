import os
import subprocess
import unittest
from unittest.mock import patch

from n0ct_setup.cli import build_parser
from n0ct_setup.services import (
    _parse_properties,
    _validate_unit,
    list_services,
    service_action,
)


class SystemdServiceTests(unittest.TestCase):
    def test_parse_properties_keeps_full_values_and_separates_units(self):
        records = _parse_properties(
            "Id=alpha.service\nDescription=Alpha service\nExecStart={ path=/usr/bin/alpha ; argv[]=/usr/bin/alpha }\n\n"
            "Id=beta.service\nActiveState=failed\n"
        )
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["ExecStart"], "{ path=/usr/bin/alpha ; argv[]=/usr/bin/alpha }")
        self.assertEqual(records[1]["ActiveState"], "failed")

    def test_service_unit_validation_rejects_paths_and_non_service_units(self):
        self.assertEqual(_validate_unit("sshd.service"), "sshd.service")
        for invalid in ("../sshd.service", "/etc/systemd/system/sshd.service", "sshd.socket", "bad name.service"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    _validate_unit(invalid)

    @patch("n0ct_setup.services._systemctl")
    def test_inventory_combines_unit_file_and_runtime_state(self, systemctl):
        systemctl.side_effect = [
            subprocess.CompletedProcess(
                ["systemctl"], 0,
                stdout="alpha.service enabled enabled\nbeta.service disabled enabled\n",
                stderr="",
            ),
            subprocess.CompletedProcess(
                ["systemctl"], 0,
                stdout=(
                    "alpha.service loaded active running Alpha daemon\n"
                    "beta.service loaded inactive dead Beta daemon\n"
                    "transient.service loaded active running Runtime-only service\n"
                ),
                stderr="",
            ),
            subprocess.CompletedProcess(
                ["systemctl"], 0,
                stdout=(
                    "Id=alpha.service\nDescription=Alpha daemon\nLoadState=loaded\n"
                    "ActiveState=active\nSubState=running\nMainPID=123\n\n"
                    "Id=beta.service\nDescription=Beta daemon\nLoadState=loaded\n"
                    "ActiveState=inactive\nSubState=dead\nMainPID=0\n\n"
                    "Id=transient.service\nDescription=Runtime-only service\nLoadState=loaded\n"
                    "ActiveState=active\nSubState=running\nMainPID=456\nUnitFileState=transient\n"
                ),
                stderr="",
            ),
        ]
        inventory = list_services()
        self.assertEqual(inventory["count"], 3)
        alpha, beta, transient = inventory["services"]
        self.assertEqual(alpha["unit"], "alpha.service")
        self.assertEqual(alpha["unit_file_state"], "enabled")
        self.assertTrue(alpha["is_running"])
        self.assertEqual(alpha["main_pid"], "123")
        self.assertEqual(beta["unit_file_state"], "disabled")
        self.assertFalse(beta["is_running"])
        self.assertEqual(transient["unit"], "transient.service")
        self.assertEqual(transient["unit_file_state"], "transient")
        self.assertTrue(transient["is_running"])

    @patch("n0ct_setup.services._systemctl")
    @patch("n0ct_setup.services.os.geteuid", return_value=1000)
    def test_service_mutations_require_root(self, _geteuid, systemctl):
        with self.assertRaises(PermissionError):
            service_action("sshd.service", "disable")
        systemctl.assert_not_called()

    def test_cli_exposes_services_list_show_and_action_commands(self):
        parser = build_parser()
        listed = parser.parse_args(["services", "list", "--json"])
        shown = parser.parse_args(["services", "show", "sshd.service", "--json"])
        changed = parser.parse_args(["services", "action", "sshd.service", "disable", "--json"])
        self.assertEqual(listed.services_command, "list")
        self.assertEqual(shown.unit, "sshd.service")
        self.assertEqual(changed.action, "disable")

    def test_unknown_actions_are_rejected(self):
        with patch("n0ct_setup.services.os.geteuid", return_value=0):
            with self.assertRaises(ValueError):
                service_action("sshd.service", "mask")

    def test_oneshot_active_exited_unit_is_not_reported_as_running(self):
        from n0ct_setup.services import _service_row

        row = _service_row({
            "Id": "maintenance.service",
            "ActiveState": "active",
            "SubState": "exited",
            "MainPID": "0",
        })
        self.assertFalse(row["is_running"])
        self.assertFalse(row["is_failed"])

    def test_service_unit_names_cannot_be_parsed_as_systemctl_options(self):
        with self.assertRaises(ValueError):
            _validate_unit("--help.service")


if __name__ == "__main__":
    unittest.main()
