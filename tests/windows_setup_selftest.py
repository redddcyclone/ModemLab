"""Windows installation tests without a native Windows host."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "runners/common"))

import windows_setup as setup


class WindowsSetupTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.base = Path(self.tmp.name)
        self.pointer = self.base / "bridge.local.json"
        self.install_root = self.base / "ModemLab"

        self.mapping = setup.read_map(
            ROOT / "windows/serial.example.json"
        )

        self.config = {
            "modems": {
                name: {
                    "serial": url,
                    "baudrate": self.mapping["ports"][name]["baudrate"],
                }
                for name, url in setup.urls(self.mapping).items()
            }
        }

        self.map_file = self.base / "mapping.json"
        self.map_file.write_text(json.dumps(self.mapping))

    def fake_native(self, command, cwd):
        if command[1:3] == ["-m", "venv"]:
            python = cwd / "windows/.venv/Scripts/python.exe"
            python.parent.mkdir(parents=True)
            python.touch()

    def install(self, **kwargs):
        with patch.object(
            setup, "native_python", return_value=["py.exe"]
        ), patch.object(
            setup, "local_appdata", return_value=self.install_root
        ), patch.object(
            setup, "windows_path", side_effect=str
        ), patch.object(
            setup, "run_native", side_effect=self.fake_native
        ):
            return setup.install(
                self.config,
                pointer=self.pointer,
                **kwargs,
            )

    def test_first_install(self):
        kit = self.install(map_file=self.map_file)

        self.assertTrue(kit.is_dir())

        self.assertEqual(
            setup.read_map(kit / "windows/serial.local.json"),
            self.mapping,
        )

        self.assertEqual(
            json.loads(self.pointer.read_text()),
            {"kit": str(kit)},
        )

        self.assertEqual(
            self.pointer.stat().st_mode & 0o777,
            0o600,
        )

    def test_reinstall_preserves_old_kit(self):
        old = self.install(map_file=self.map_file)
        new = self.install()

        self.assertNotEqual(old, new)
        self.assertTrue(old.is_dir())
        self.assertTrue(new.is_dir())

        self.assertEqual(
            setup.read_map(new / "windows/serial.local.json"),
            self.mapping,
        )

        self.assertEqual(
            json.loads(self.pointer.read_text())["kit"],
            str(new),
        )

    def test_explicit_mapping(self):
        ports = [
            f"{name}={entry['device']}:{entry['port']}"
            for name, entry in self.mapping["ports"].items()
        ]

        kit = self.install(ports=ports)

        self.assertEqual(
            setup.read_map(kit / "windows/serial.local.json"),
            self.mapping,
        )

    def test_first_install_requires_mapping(self):
        with self.assertRaisesRegex(ValueError, "No existing"):
            self.install()

        self.assertFalse(self.pointer.exists())

    def test_configuration_mismatch(self):
        name = next(iter(self.config["modems"]))

        self.config["modems"][name]["serial"] = "/dev/ttyUSB0"

        with patch.object(setup, "native_python") as native:
            with self.assertRaisesRegex(ValueError, "does not match"):
                setup.install(
                    self.config,
                    pointer=self.pointer,
                    map_file=self.map_file,
                )

            native.assert_not_called()

        self.assertFalse(self.pointer.exists())

    def test_baudrate_mismatch(self):
        name = next(iter(self.config["modems"]))
        self.config["modems"][name]["baudrate"] = 9600

        with self.assertRaisesRegex(ValueError, "Baudrate mismatch"):
            self.install(map_file=self.map_file)

        self.assertFalse(self.pointer.exists())

    def test_network_restriction(self):
        self.mapping["bind"] = "192.0.2.10"
        self.mapping["allow"] = ["192.0.2.20/32"]

        self.map_file.write_text(json.dumps(self.mapping))

        with self.assertRaisesRegex(ValueError, "Automatic WSL"):
            self.install(map_file=self.map_file)

    def test_failed_install_preserves_active_kit(self):
        old = self.install(map_file=self.map_file)
        previous = self.pointer.read_bytes()

        with patch.object(
            setup, "native_python", return_value=["py.exe"]
        ), patch.object(
            setup, "local_appdata", return_value=self.install_root
        ), patch.object(
            setup, "windows_path", side_effect=str
        ), patch.object(
            setup,
            "run_native",
            side_effect=subprocess.CalledProcessError(1, "venv"),
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                setup.install(self.config, pointer=self.pointer)

        self.assertEqual(self.pointer.read_bytes(), previous)
        self.assertTrue(old.is_dir())
        self.assertEqual(list(self.install_root.iterdir()), [old])

    def test_publish_detects_changed_pointer(self):
        self.pointer.write_text("changed")

        with self.assertRaisesRegex(RuntimeError, "changed"):
            setup.publish(self.pointer, None, self.base)

        self.assertEqual(self.pointer.read_text(), "changed")

    def test_native_python_fallback(self):
        with patch.object(
            setup.shutil, "which", side_effect=lambda name: name
        ), patch.object(
            setup.subprocess, "run",
            side_effect=[
                subprocess.CompletedProcess([], 1, "", ""),
                subprocess.CompletedProcess(
                    [], 0, "MODEMLAB_WINDOWS_PYTHON\n", ""
                ),
            ],
        ):
            self.assertEqual(
                setup.native_python(),
                ["python.exe"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
