"""Non-privileged tests for host preparation."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

import host_setup
from packet_capture import find_tcpdump


class HostSetupTests(unittest.TestCase):

    def test_create_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "example.toml"
            target = base / "private/local.toml"

            source.write_text("[lab]\nname = 'test'\n")

            self.assertTrue(
                host_setup.init_config(target, source)
            )

            self.assertEqual(
                target.read_bytes(),
                source.read_bytes(),
            )

            self.assertEqual(
                target.stat().st_mode & 0o777,
                0o600,
            )

    def test_preserve_existing_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "example.toml"
            target = base / "local.toml"

            source.write_text("example")
            target.write_text("private configuration")

            self.assertFalse(
                host_setup.init_config(target, source)
            )

            self.assertEqual(
                target.read_text(),
                "private configuration",
            )

    def test_reject_config_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(RuntimeError):
                host_setup.init_config(
                    Path(temporary),
                    Path(temporary) / "example",
                )

    def test_permission_classification(self):
        for message in (
            "Operation not permitted",
            "Permission denied",
            "You don't have permission",
        ):
            self.assertTrue(
                host_setup.permission_failure(message)
            )

        for message in (
            "No such device",
            "Invalid filter expression",
            "Unknown interface",
        ):
            self.assertFalse(
                host_setup.permission_failure(message)
            )

    def test_existing_capture_requires_no_admin(self):
        with patch.object(
            host_setup, "capture_probe",
            return_value=(True, ""),
        ), patch.object(
            host_setup, "live_selftest",
            return_value=0,
        ) as live, patch.object(
            host_setup, "admin"
        ) as admin:

            self.assertEqual(
                host_setup.configure_capture(),
                0,
            )

            live.assert_called_once()
            admin.assert_not_called()

    def test_sbin_discovery(self):
        with patch.dict(
            os.environ,
            {"PATH": "/custom/bin"},
        ), patch(
            "packet_capture.shutil.which",
            return_value="/usr/sbin/tcpdump",
        ) as which:

            self.assertEqual(
                find_tcpdump(),
                "/usr/sbin/tcpdump",
            )

            self.assertIn(
                "/usr/sbin",
                which.call_args.kwargs["path"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
