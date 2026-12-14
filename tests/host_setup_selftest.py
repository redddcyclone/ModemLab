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
from packet_capture import find_tcpdump, PacketCapture
from unittest.mock import Mock
import struct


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

    def test_public_config_template(self):
        from configuration import tomllib, dial_number
        from modem_profiles import resolve_modem
        from error_control import select_policy

        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "local.toml"
            self.assertTrue(host_setup.init_config(target))
            with target.open("rb") as stream:
                config = tomllib.load(stream)
            self.assertEqual(set(config["servers"]),
                             {"dmodem", "binmodem", "libv90modem", "v90modem"})
            self.assertEqual(select_policy(config, None), "auto")
            self.assertEqual(dial_number(config, "dmodem"), "299")
            self.assertEqual(dial_number(config, "dmodem", "123#"), "123#")
            for modem in config["modems"].values():
                self.assertEqual(resolve_modem(modem)["serial"], "")
            for backend in config["servers"]:
                capture = PacketCapture(config, Path(temporary), server=backend)
                self.assertEqual(capture.capture_settings(), ("any", "127.0.0.1"))
            # Exercise the user-facing override precedence without network I/O.
            config["capture"]["pcap_interface"] = "lo"
            config["servers"]["dmodem"]["pcap_interface"] = "eth0"
            capture = PacketCapture(config, Path(temporary), server="dmodem")
            self.assertEqual(capture.capture_settings(), ("eth0", "127.0.0.1"))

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


class OptionalCaptureTests(unittest.TestCase):

    def setUp(self):
        self.environment = patch.dict(os.environ, {})
        self.environment.start()
        self.addCleanup(self.environment.stop)

        os.environ.pop("MODEMLAB_PCAP", None)

        self.config = {
            "capture": {
                "enabled": True,
                "rtp": True,
            },
        }

    def test_doctor_disabled(self):
        config = {
            "capture": {"enabled": False},
        }

        with patch.object(
            host_setup, "load_config",
            return_value=config,
        ), patch.object(
            host_setup, "capture_probe"
        ) as probe, patch.object(
            host_setup, "live_selftest"
        ) as live, patch.object(
            host_setup, "admin"
        ) as admin:

            self.assertEqual(host_setup.doctor(), 0)
            probe.assert_not_called()
            live.assert_not_called()
            admin.assert_not_called()

    def test_doctor_capture_unavailable(self):
        for error in (
            "tcpdump unavailable",
            "Operation not permitted",
            "Permission denied",
            "No such device",
        ):
            with self.subTest(error=error):
                with patch.object(
                    host_setup, "load_config",
                    return_value=self.config,
                ), patch.object(
                    host_setup, "capture_probe",
                    return_value=(False, error),
                ), patch.object(
                    host_setup, "live_selftest"
                ) as live, patch.object(
                    host_setup, "admin"
                ) as admin:

                    self.assertEqual(
                        host_setup.doctor(), 0
                    )

                    live.assert_not_called()
                    admin.assert_not_called()

    def test_doctor_failed_live_capture(self):
        with patch.object(
            host_setup, "load_config",
            return_value=self.config,
        ), patch.object(
            host_setup, "capture_probe",
            return_value=(True, ""),
        ), patch.object(
            host_setup, "live_selftest",
            return_value=1,
        ) as live, patch.object(
            host_setup, "admin"
        ) as admin:

            self.assertEqual(host_setup.doctor(), 0)
            live.assert_called_once()
            admin.assert_not_called()

    def test_doctor_successful_capture(self):
        with patch.object(
            host_setup, "load_config",
            return_value=self.config,
        ), patch.object(
            host_setup, "capture_probe",
            return_value=(True, ""),
        ), patch.object(
            host_setup, "live_selftest",
            return_value=0,
        ) as live:

            self.assertEqual(host_setup.doctor(), 0)
            live.assert_called_once()

    def test_doctor_invalid_config_remains_fatal(self):
        with patch.object(
            host_setup, "load_config",
            side_effect=ValueError("Invalid config"),
        ), patch.object(
            host_setup, "capture_probe"
        ) as probe:

            with self.assertRaises(ValueError):
                host_setup.doctor()

            probe.assert_not_called()

    def test_capture_disabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = PacketCapture(
                {"capture": {"rtp": False}},
                temporary,
                loopback=True,
            )

            with patch(
                "packet_capture.subprocess.Popen"
            ) as spawn:

                capture.start()
                result = capture.stop()

                self.assertEqual(
                    result["status"], "disabled"
                )

                spawn.assert_not_called()

    def test_capture_missing_tcpdump(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = PacketCapture(
                self.config,
                temporary,
                loopback=True,
            )

            with patch(
                "packet_capture.find_tcpdump",
                return_value=None,
            ), patch(
                "packet_capture.subprocess.Popen"
            ) as spawn:

                capture.start()
                result = capture.stop()

                self.assertEqual(
                    result["status"], "failed"
                )

                self.assertIn(
                    "tcpdump unavailable",
                    result["error"],
                )

                self.assertFalse(result["success"])
                spawn.assert_not_called()

    def test_capture_permission_denied(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = PacketCapture(
                self.config,
                temporary,
                loopback=True,
            )

            with patch(
                "packet_capture.find_tcpdump",
                return_value="/usr/sbin/tcpdump",
            ), patch(
                "packet_capture.subprocess.Popen",
                side_effect=PermissionError(
                    "Permission denied"
                ),
            ):

                capture.start()
                result = capture.stop()

                self.assertEqual(
                    result["status"], "failed"
                )

                self.assertIn(
                    "Permission denied",
                    result["error"],
                )

                self.assertIn(
                    "validation_error", result
                )

                self.assertFalse(result["success"])

    def test_capture_process_startup_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = PacketCapture(
                self.config,
                temporary,
                loopback=True,
            )

            process = Mock()
            process.poll.return_value = 1
            process.returncode = 1

            def spawn(*args, **kwargs):
                stream = kwargs["stderr"]

                stream.write(
                    b"tcpdump: Operation not permitted\n"
                )

                stream.flush()
                return process

            with patch(
                "packet_capture.find_tcpdump",
                return_value="/usr/sbin/tcpdump",
            ), patch(
                "packet_capture.subprocess.Popen",
                side_effect=spawn,
            ):

                capture.start()
                result = capture.stop()

                self.assertEqual(
                    result["status"], "failed"
                )

                self.assertIn(
                    "Operation not permitted",
                    result["error"],
                )

                self.assertFalse(result["success"])

    def test_capture_runtime_failure_is_not_empty(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = PacketCapture(
                self.config,
                temporary,
                loopback=True,
            )

            # Valid PCAP header with zero packets.
            capture.path.write_bytes(
                struct.pack(
                    "<IHHIIII",
                    0xa1b2c3d4,
                    2, 4, 0, 0, 65535, 1,
                )
            )

            capture.log.write_text(
                "0 packets captured\n"
                "0 packets received by filter\n"
                "0 packets dropped by kernel\n"
            )

            process = Mock()
            process.poll.return_value = 1
            process.returncode = 1

            capture.process = process
            capture.result["status"] = "running"

            result = capture.stop()

            self.assertEqual(result["status"], "failed")
            self.assertFalse(result["success"])
            self.assertEqual(result["packets"], 0)
            self.assertEqual(result["returncode"], 1)
            self.assertIn("error", result)


class CaptureInterfaceTests(unittest.TestCase):

    def test_loopback_selftest_uses_any(self):
        capture = PacketCapture({}, ".", loopback=True)

        self.assertEqual(
            capture.capture_settings(),
            ("any", "127.0.0.1"),
        )

    def test_local_sip_peer_uses_any(self):
        capture = PacketCapture(
            {"asterisk": {"host": "127.0.0.1"}},
            ".",
        )

        self.assertEqual(
            capture.capture_settings(),
            ("any", "127.0.0.1"),
        )

    def test_remote_sip_peer_uses_any(self):
        capture = PacketCapture(
            {"asterisk": {"host": "192.0.2.1"}},
            ".",
        )

        self.assertEqual(
            capture.capture_settings(),
            ("any", "192.0.2.1"),
        )

    def test_explicit_interface_preserved(self):
        capture = PacketCapture(
            {
                "asterisk": {"host": "127.0.0.1"},
                "capture": {"pcap_interface": "lo"},
            },
            ".",
        )

        self.assertEqual(
            capture.capture_settings(),
            ("lo", "127.0.0.1"),
        )

    def test_server_interface_takes_precedence(self):
        capture = PacketCapture(
            {
                "asterisk": {"host": "127.0.0.1"},
                "capture": {"pcap_interface": "lo"},
                "servers": {
                    "v90modem": {
                        "pcap_interface": "eth1",
                    },
                },
            },
            ".",
            server="v90modem",
        )

        self.assertEqual(
            capture.capture_settings(),
            ("eth1", "127.0.0.1"),
        )


class DModemNativePTYTests(unittest.TestCase):

    def setUp(self):
        sys.path.insert(
            0, str(ROOT / "runners/servers")
        )

        import dmodem

        self.runner = dmodem

    def test_native_pty_discovery(self):
        import pty

        master, slave = pty.openpty()

        try:
            device = Path(os.ttyname(slave))
            os.chmod(device, 0o600)

            with tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp) / "server.log"

                log.write_text(
                    "modem `modemlab1234' created. "
                    f"TTY is `{device}'\n"
                )

                process = Mock()
                process.poll.return_value = None

                self.assertEqual(
                    self.runner.wait_native_pty(
                        process, log,
                        "modemlab1234",
                        timeout=1,
                    ),
                    device,
                )

        finally:
            os.close(slave)
            os.close(master)

    def test_native_pty_rejects_other_modem(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"

            log.write_text(
                "modem `different' created. "
                "TTY is `/dev/pts/0'\n"
            )

            process = Mock()
            process.poll.return_value = None

            with self.assertRaisesRegex(
                RuntimeError, "Timeout"
            ):
                self.runner.wait_native_pty(
                    process, log,
                    "modemlab1234",
                    timeout=0.1,
                )

    def test_native_pty_rejects_non_pts_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"

            log.write_text(
                "modem `modemlab1234' created. "
                "TTY is `/dev/ttyS0'\n"
            )

            process = Mock()
            process.poll.return_value = None

            with self.assertRaisesRegex(
                RuntimeError, "Timeout"
            ):
                self.runner.wait_native_pty(
                    process, log,
                    "modemlab1234",
                    timeout=0.1,
                )

    def test_native_pty_rejects_exited_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"

            process = Mock()
            process.poll.return_value = 1

            with self.assertRaisesRegex(
                RuntimeError, "exited"
            ):
                self.runner.wait_native_pty(
                    process, log,
                    "modemlab1234",
                    timeout=0.1,
                )


class DModemResponseFramingTests(unittest.TestCase):

    def setUp(self):
        sys.path.insert(
            0, str(ROOT / "runners/servers")
        )

        import dmodem

        self.runner = dmodem

    def test_connect_preserves_first_binary_byte(self):
        import io

        payloads = (
            b"\x19\xff\x00",
            b"\n\x19\xff",
            b"\r\x19\xff",
            b"\x00\x19\xff",
            bytes(range(256)),
        )

        for payload in payloads:
            with self.subTest(payload=payload[:8]):
                source = io.BytesIO(
                    b"\r\nRING\r\n"
                    b"\r\nCONNECT 31200\r\n"
                    + payload
                )

                port = Mock()
                port.read.side_effect = source.read

                process = Mock()
                process.poll.return_value = None

                transcript = io.StringIO()

                line = self.runner.wait_connection(
                    port,
                    process,
                    2,
                    transcript,
                    complete_crlf=True,
                )

                self.assertEqual(
                    line, "CONNECT 31200"
                )

                port.write.assert_called_once_with(
                    b"ATA\r"
                )

                self.assertEqual(
                    source.read(), payload
                )

    def test_fragmented_crlf(self):
        import time

        # Simulate the CR and LF arriving in separate reads,
        # with an intervening serial read timeout.
        wire = [
            bytes([value])
            for value in b"\r\nCONNECT 31200\r"
        ]

        wire.extend([
            b"",
            b"",
            b"\n",
            b"\x19",
            b"\xff",
        ])

        port = Mock()
        port.read.side_effect = wire

        line = self.runner.read_line(
            port,
            time.monotonic() + 2,
            complete_crlf=True,
        )

        self.assertEqual(
            line, "CONNECT 31200"
        )

        self.assertEqual(port.read(1), b"\x19")
        self.assertEqual(port.read(1), b"\xff")

    def test_legacy_cr_terminated_reader(self):
        import io
        import time

        port = io.BytesIO(
            b"CONNECT 31200\r\x19\x00"
        )

        line = self.runner.read_line(
            port,
            time.monotonic() + 2,
        )

        self.assertEqual(
            line, "CONNECT 31200"
        )

        self.assertEqual(
            port.read(), b"\x19\x00"
        )


class DModemBoundedEchoTests(unittest.TestCase):

    def setUp(self):
        sys.path.insert(
            0, str(ROOT / "runners/servers")
        )

        import dmodem

        self.runner = dmodem

    def fixture(self, wire):
        import io

        source = io.BytesIO(wire)
        echoed = bytearray()

        port = Mock()
        port.in_waiting = 4096
        port.read.side_effect = source.read

        def write(data):
            echoed.extend(data)
            return len(data)

        port.write.side_effect = write

        process = Mock()
        process.poll.return_value = None

        result = {
            "rx_bytes": 0,
            "tx_bytes": 0,
        }

        return port, process, result, echoed

    def test_exact_payload_and_terminal(self):
        payload = bytes(range(256)) * 32
        terminal = b"\r\nNO CARRIER\r\n"

        port, process, result, echoed = self.fixture(
            payload + terminal
        )

        self.runner.echo_bounded_data(
            port, process, 2, result, len(payload)
        )

        self.assertEqual(echoed, payload)
        self.assertEqual(result["rx_bytes"], len(payload))
        self.assertEqual(result["tx_bytes"], len(payload))

        self.assertEqual(
            result["pty_rx_bytes"],
            len(payload) + len(terminal),
        )

        self.assertTrue(result["hangup_observed"])

        self.assertEqual(
            result["terminal_bytes_hex"],
            terminal.hex(),
        )

    def test_terminal_like_sequence_is_valid_payload(self):
        terminal = b"\r\nNO CARRIER\r\n"
        payload = terminal + b"\x00\xff" + terminal

        port, process, result, echoed = self.fixture(
            payload + terminal
        )

        self.runner.echo_bounded_data(
            port, process, 2, result, len(payload)
        )

        self.assertEqual(echoed, payload)
        self.assertTrue(result["hangup_observed"])

    def test_unexpected_extra_data_rejected(self):
        payload = b"\x01\x02\x03"

        port, process, result, echoed = self.fixture(
            payload + b"EXTRA"
        )

        with self.assertRaisesRegex(
            RuntimeError, "Unexpected bytes"
        ):
            self.runner.echo_bounded_data(
                port, process, 2, result, len(payload)
            )

        self.assertEqual(echoed, payload)
        self.assertFalse(result["hangup_observed"])

    def test_incomplete_terminal_rejected(self):
        payload = b"\x01\x02\x03"

        port, process, result, echoed = self.fixture(
            payload + b"\r\nNO CAR"
        )

        with self.assertRaisesRegex(
            RuntimeError, "Timeout"
        ):
            self.runner.echo_bounded_data(
                port, process, 0.05, result, len(payload)
            )

        self.assertEqual(echoed, payload)
        self.assertFalse(result["hangup_observed"])

    def test_bounded_call_requires_native_hangup(self):
        from orchestrator import evaluate

        size = 4096

        report = {
            "client": {
                "returncode": 0,
                "result": {
                    "success": True,
                    "hangup_confirmed": True,
                    "roundtrip": {
                        "success": True,
                        "hash_match": True,
                        "verified_bytes": size,
                    },
                },
            },
            "server": {
                "returncode": 0,
                "result": {
                    "success": True,
                    "connected": True,
                    "rx_bytes": size,
                    "tx_bytes": size,
                    "expected_bytes": size,
                    "returncode": 0,
                    "hangup_observed": False,
                },
            },
        }

        self.assertFalse(
            evaluate(report, "dmodem", size)["success"]
        )

        server = report["server"]["result"]
        server["hangup_observed"] = True

        self.assertTrue(
            evaluate(report, "dmodem", size)["success"]
        )

        server["returncode"] = -11

        self.assertFalse(
            evaluate(report, "dmodem", size)["success"]
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
