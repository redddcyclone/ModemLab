"""Asterisk configuration generation tests."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import tomllib
from asterisk_setup import render, render_dedicated, save
from asterisk_setup import ROUTE_CONTEXT, DENY_CONTEXT
from asterisk_container import inspect_config, container_name, managed
from unittest.mock import patch
import subprocess


class AsteriskSetupTests(unittest.TestCase):

    def setUp(self):
        with (ROOT / "config/lab.example.toml").open("rb") as f:
            self.config = tomllib.load(f)

    def render(self, host=None):
        return render(self.config, "transport-udp", host)

    def test_four_routes(self):
        files = self.render()
        manifest = json.loads(files["manifest.json"])

        self.assertEqual(len(manifest["routes"]), 4)

        pjsip = files["pjsip-modemlab.conf"]
        dialplan = files["extensions-modemlab.conf"]

        for route in manifest["routes"]:
            self.assertIn(
                f"contact=sip:{route['extension']}@"
                f"127.0.0.1:{route['sip_port']}",
                pjsip,
            )

            self.assertIn(
                f"Dial(PJSIP/{route['endpoint']})",
                dialplan,
            )

    def test_media_policy(self):
        pjsip = self.render()["pjsip-modemlab.conf"]

        for setting in (
            "allow=ulaw",
            "direct_media=no",
            "timers=no",
            "fax_detect=no",
            "t38_udptl=no",
            "dtmf_mode=inband",
            "qualify_frequency=0",
        ):
            self.assertEqual(
                pjsip.splitlines().count(setting), 4
            )

    def test_custom_extension_and_port(self):
        self.config["servers"]["v90modem"].update(
            extension="0088",
            sip_port=5092,
        )

        files = self.render()

        self.assertIn(
            "contact=sip:0088@127.0.0.1:5092",
            files["pjsip-modemlab.conf"],
        )

    def test_duplicate_extension(self):
        self.config["servers"]["dmodem"]["extension"] = "99"

        with self.assertRaisesRegex(ValueError, "Duplicate extension"):
            self.render()

    def test_duplicate_port(self):
        self.config["servers"]["dmodem"]["sip_port"] = 5072

        with self.assertRaisesRegex(ValueError, "Duplicate SIP port"):
            self.render()

    def test_invalid_values(self):
        for value in ("99\n[evil]", "_X.", "${EXTEN}"):
            self.config["servers"]["v90modem"]["extension"] = value

            with self.assertRaises(ValueError):
                self.render()

        self.config["servers"]["v90modem"]["extension"] = "99"

        for port in (0, -1, 65536, True, "5072"):
            self.config["servers"]["v90modem"]["sip_port"] = port

            with self.assertRaises(ValueError):
                self.render()

    def test_transport_validation(self):
        for name in ("", "udp\nallow=all", "udp;invalid"):
            with self.assertRaises(ValueError):
                render(self.config, name)

    def test_context_validation(self):
        for context in (ROUTE_CONTEXT, DENY_CONTEXT, "bad\nname"):
            self.config["asterisk"]["context"] = context

            with self.assertRaises(ValueError):
                self.render()

    def test_local_port_conflict(self):
        self.config["servers"]["v90modem"]["sip_port"] = 5060

        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.render()

    def test_remote_pbx(self):
        self.config["asterisk"]["host"] = "192.0.2.10"

        with self.assertRaisesRegex(ValueError, "Remote PBX"):
            self.render()

        files = self.render("192.0.2.20")

        self.assertIn(
            "contact=sip:99@192.0.2.20:5072",
            files["pjsip-modemlab.conf"],
        )

    def test_invalid_address(self):
        for address in ("0.0.0.0", "224.0.0.1", "bad", "::1"):
            with self.assertRaises(ValueError):
                self.render(address)

    def test_partial_configuration(self):
        del self.config["servers"]["binmodem"]

        files = self.render()
        manifest = json.loads(files["manifest.json"])

        self.assertEqual(len(manifest["routes"]), 3)

    def test_deterministic_and_nonmutating(self):
        before = copy.deepcopy(self.config)

        self.assertEqual(self.render(), self.render())
        self.assertEqual(self.config, before)

    def test_save_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "generated"

            files = self.render()

            save(destination, files)

            for name, contents in files.items():
                path = destination / name

                self.assertEqual(path.read_text(), contents)

            with self.assertRaises(FileExistsError):
                save(destination, files)

    def test_access_context_isolation(self):
        files = self.render()

        self.assertIn(
            f"context={DENY_CONTEXT}",
            files["pjsip-modemlab.conf"],
        )

        self.assertIn(
            f"[{ROUTE_CONTEXT}]",
            files["extensions-modemlab.conf"],
        )

        self.assertNotIn(
            "[interno]",
            files["extensions-modemlab.conf"],
        )


    def test_deny_context_without_wildcard(self):
        files = self.render()

        self.assertNotIn(
            "exten => _.",
            files["extensions-modemlab.conf"],
        )

        self.assertIn(
            "exten => s,1,Hangup()",
            files["extensions-modemlab.conf"],
        )

    def test_dedicated_configuration(self):
        files = render_dedicated(self.config)

        expected = {
            "pjsip.conf",
            "pjsip-modemlab.conf",
            "pjsip-atas.conf",
            "extensions.conf",
            "extensions-modemlab.conf",
            "rtp.conf",
            "modules.conf",
            "manager.conf",
            "http.conf",
            "logger.conf",
            "manifest.json",
            "INSTALL.txt",
        }

        self.assertEqual(set(files), expected)

        self.assertIn(
            "bind=127.0.0.1:5060",
            files["pjsip.conf"],
        )

        self.assertIn(
            'include "pjsip-modemlab.conf"',
            files["pjsip.conf"],
        )

        self.assertIn(
            f"include => {ROUTE_CONTEXT}",
            files["extensions.conf"],
        )

        self.assertIn(
            "enabled=no", files["manager.conf"]
        )

        self.assertIn(
            "enabled=no", files["http.conf"]
        )

    def test_authenticated_ata_accounts(self):
        files = render_dedicated(
            self.config,
            bind="0.0.0.0",
            atas=["101", "102"],
        )

        manifest = json.loads(files["manifest.json"])

        self.assertEqual(
            len(manifest["ata_accounts"]), 2
        )

        pjsip = files["pjsip-atas.conf"]

        for extension in ("101", "102"):
            self.assertTrue(
                f"username={extension}" in pjsip
            )

            self.assertTrue(
                f"auth=modemlab-ata-{extension}-auth"
                in pjsip
            )

        passwords = [
            line.split("=", 1)[1]
            for line in pjsip.splitlines()
            if line.startswith("password=")
        ]

        self.assertEqual(len(passwords), 2)
        self.assertEqual(len(set(passwords)), 2)

        import re

        for password in passwords:
            self.assertTrue(
                re.fullmatch(r"[0-9a-f]{48}", password)
                is not None
            )

            self.assertTrue(
                password in files["ATA-CREDENTIALS.txt"]
            )

            for filename, content in files.items():
                if filename not in (
                    "ATA-CREDENTIALS.txt",
                    "pjsip-atas.conf",
                ):
                    self.assertFalse(password in content)

        again = render_dedicated(
            self.config,
            atas=["101", "102"],
        )

        self.assertTrue(
            files["ATA-CREDENTIALS.txt"]
            != again["ATA-CREDENTIALS.txt"]
        )

    def test_ata_extension_collisions(self):
        for atas in (
            ["99"],
            ["101", "101"],
            ["101\n[bad]"],
            ["_X."],
        ):
            with self.assertRaises(ValueError):
                render_dedicated(
                    self.config, atas=atas
                )

    def test_rtp_range_validation(self):
        for start, end in (
            (12001, 12100),
            (12000, 12010),
            (100, 200),
            (12000, 70000),
            (12100, 12000),
            (5000, 5100),
        ):
            with self.assertRaises(ValueError):
                render_dedicated(
                    self.config,
                    rtp_start=start,
                    rtp_end=end,
                )

        files = render_dedicated(
            self.config,
            rtp_start=18000,
            rtp_end=18100,
        )

        self.assertIn(
            "rtpstart=18000",
            files["rtp.conf"],
        )

    def test_bind_validation(self):
        for bind in (
            "224.0.0.1",
            "169.254.1.1",
            "192.0.2.20",
            "::1",
            "bad",
        ):
            with self.assertRaises(ValueError):
                render_dedicated(
                    self.config, bind=bind
                )

    def test_private_output_permissions(self):
        files = render_dedicated(
            self.config, atas=["101"]
        )

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "dedicated"

            save(destination, files)

            self.assertEqual(
                destination.stat().st_mode & 0o777,
                0o700,
            )

            for path in destination.iterdir():
                self.assertEqual(
                    path.stat().st_mode & 0o777,
                    0o600,
                )


    def test_container_private_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "pbx"

            save(destination, render_dedicated(self.config))

            path, manifest = inspect_config(destination)

            self.assertEqual(path, destination.resolve())
            self.assertTrue(manifest["dedicated"])

            (destination / "pjsip.conf").chmod(0o644)

            with self.assertRaises(ValueError):
                inspect_config(destination)

    def test_container_lan_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "pbx"

            save(
                destination,
                render_dedicated(
                    self.config, bind="0.0.0.0"
                ),
            )

            with self.assertRaisesRegex(
                ValueError, "requires --allow-lan"
            ):
                inspect_config(destination)

            inspect_config(destination, allow_lan=True)

    def test_container_binding_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "pbx"

            save(destination, render_dedicated(self.config))

            path = destination / "pjsip.conf"

            path.write_text(
                path.read_text().replace(
                    "127.0.0.1:5060",
                    "0.0.0.0:5060",
                )
            )

            with self.assertRaises(ValueError):
                inspect_config(destination, allow_lan=True)

    def test_container_missing_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "pbx"

            save(destination, render_dedicated(self.config))

            (destination / "rtp.conf").unlink()

            with self.assertRaises(ValueError):
                inspect_config(destination)

    def test_container_unrelated_instance_protected(self):
        result = subprocess.CompletedProcess(
            [], 0, stdout="unrelated\n", stderr=""
        )

        with patch(
            "asterisk_container.docker",
            return_value=result,
        ):
            with self.assertRaisesRegex(
                RuntimeError, "unrelated container"
            ):
                managed("existing-pbx")

    def test_container_name_validation(self):
        self.assertEqual(
            container_name("modemlab-test"),
            "modemlab-test",
        )

        for value in ("", "-bad", "bad name", "bad/name"):
            with self.assertRaises(ValueError):
                container_name(value)


class NativeAsteriskTests(unittest.TestCase):

    def test_native_checksum_valid(self):
        import asterisk_native as native

        digest = "a" * 64

        self.assertEqual(
            native.checksum(
                digest + "  asterisk.tar.gz\n",
                "asterisk.tar.gz",
            ),
            digest,
        )

        self.assertEqual(
            native.checksum(
                digest.upper() + " *asterisk.tar.gz",
                "asterisk.tar.gz",
            ),
            digest,
        )

    def test_native_checksum_invalid(self):
        import asterisk_native as native

        for value in (
            "",
            "invalid",
            "a" * 64 + " wrong.tar.gz",
            "a" * 64 + "\n" + "b" * 64,
        ):
            with self.assertRaises(ValueError):
                native.checksum(value, "asterisk.tar.gz")

    def test_native_download_integrity(self):
        import hashlib
        import asterisk_native as native

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = base / "asterisk.tar.gz"
            checksum = base / "asterisk.sha256"

            archive.write_bytes(b"test archive")

            digest = hashlib.sha256(
                archive.read_bytes()
            ).hexdigest()

            checksum.write_text(
                f"{digest}  {archive.name}\n"
            )

            self.assertEqual(
                native.verify_download(archive, checksum),
                digest,
            )

            archive.write_bytes(b"corrupted")

            with self.assertRaisesRegex(
                RuntimeError, "checksum mismatch"
            ):
                native.verify_download(archive, checksum)

    def test_native_isolated_configure(self):
        import asterisk_native as native

        prefix = Path("/tmp/modemlab-native-test")

        arguments = native.configure_arguments(prefix)

        self.assertIn(
            f"--prefix={prefix}",
            arguments,
        )

        self.assertIn(
            "--with-pjproject-bundled",
            arguments,
        )

        self.assertIn(
            f"--sysconfdir={prefix}/etc",
            arguments,
        )

        self.assertIn(
            f"--localstatedir={prefix}/var",
            arguments,
        )

        for value in (
            "relative",
            "/tmp/path with spaces",
            "/tmp/path;command",
        ):
            with self.assertRaises(ValueError):
                native.configure_arguments(value)

    def test_native_existing_installation_protected(self):
        import asterisk_native as native

        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp)

            with patch.object(native, "PREFIX", prefix):
                with self.assertRaisesRegex(
                    RuntimeError, "refusing to overwrite"
                ):
                    native.install()

    def test_native_required_modules(self):
        import asterisk_native as native

        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp)

            executable = prefix / "sbin/asterisk"

            executable.parent.mkdir()
            executable.touch()
            executable.chmod(0o755)

            modules = prefix / "lib/asterisk/modules"
            modules.mkdir(parents=True)

            for name in native.REQUIRED_MODULES:
                (modules / name).touch()

            result = subprocess.CompletedProcess(
                [],
                0,
                stdout=f"Asterisk {native.VERSION}\n",
                stderr="",
            )

            with patch.object(
                native.subprocess, "run", return_value=result
            ):
                native.verify_tree(prefix)

            (modules / "chan_pjsip.so").unlink()

            with self.assertRaisesRegex(
                RuntimeError, "Missing Asterisk modules"
            ):
                native.verify_tree(prefix)


class NativeLifecycleTests(unittest.TestCase):

    def test_native_private_instance(self):
        import asterisk_native_service as service

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            directory = base / "generated"
            directory.mkdir()

            for name in service.CONFIG_FILES:
                (directory / name).write_text(
                    "; test configuration\n"
                )

            with patch.object(
                service, "BASE", base
            ), patch.object(
                service, "PREFIX", base / "prefix"
            ):
                instance = service.create_instance(directory)

            config = instance / "etc/asterisk.conf"
            text = config.read_text()

            self.assertIn(
                f"astrundir => {instance}/run",
                text,
            )

            self.assertIn(
                f"astdbdir => {instance}/db",
                text,
            )

            self.assertIn(
                f"astetcdir => {instance}/etc",
                text,
            )

            self.assertEqual(
                instance.stat().st_mode & 0o777,
                0o700,
            )

            for path in (instance / "etc").iterdir():
                self.assertEqual(
                    path.stat().st_mode & 0o777,
                    0o600,
                )

    def test_native_real_process_identity(self):
        import os
        import asterisk_native_service as service

        identity = service.process_identity(os.getpid())

        self.assertEqual(identity["pid"], os.getpid())
        self.assertTrue(identity["starttime"])
        self.assertTrue(identity["boot_id"])

        with self.assertRaises(ValueError):
            service.process_identity(1)

    def test_native_stale_state(self):
        import asterisk_native_service as service

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            with patch.object(
                service, "BASE", base
            ), patch.object(
                service, "process_identity",
                return_value=None,
            ):
                record = {
                    "instance": str(base / "pbx-test"),
                    "process": {"pid": 12345},
                }

                service.publish_state(record)

                self.assertIsNone(
                    service.active_state()
                )

                self.assertTrue(
                    service.state_path().exists()
                )

    def test_native_state_no_overwrite(self):
        import asterisk_native_service as service

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(
                service, "BASE", Path(tmp)
            ):
                service.publish_state({"original": True})

                with self.assertRaises(FileExistsError):
                    service.publish_state({"original": False})

                self.assertEqual(
                    json.loads(
                        service.state_path().read_text()
                    ),
                    {"original": True},
                )

    def test_native_root_restrictions(self):
        import asterisk_native_service as service

        with patch.object(
            service.os, "geteuid", return_value=0
        ):
            with self.assertRaises(RuntimeError):
                service.check_privileges(
                    {"bind": "127.0.0.1"}, False
                )

            service.check_privileges(
                {"bind": "127.0.0.1"}, True
            )

            with self.assertRaises(RuntimeError):
                service.check_privileges(
                    {"bind": "0.0.0.0"}, True
                )

    def test_native_stop_only_private_cli(self):
        import asterisk_native_service as service

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            record = {
                "instance": str(base / "pbx-test"),
                "process": {"pid": 12345},
            }

            with patch.object(
                service, "BASE", base
            ), patch.object(
                service, "active_state",
                return_value=record,
            ), patch.object(
                service, "cli"
            ) as cli, patch.object(
                service, "process_identity",
                return_value=None,
            ):
                service.publish_state(record)
                service.stop()

                cli.assert_called_once_with(
                    base / "pbx-test",
                    "core stop now",
                )

                self.assertFalse(
                    service.state_path().exists()
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
