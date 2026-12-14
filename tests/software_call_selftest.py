# SPDX-License-Identifier: MIT
"""Software originator planning regressions."""

import os
import socket
import sys
import unittest
import tempfile

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runners/common"))

from configuration import originator_kind
from software_call import (
    build_software_plan,
    answerer_hangup_evidence,
    finish_software_answerer,
    wait_answerer_data,
    native_software_ec_policy,
    v22_raw_profile,
    b212_raw_profile,
    requires_answerer_data_ready,
)
from v90modem_caller import caller_environment
from socket_dte import SocketDTE
from call_series import stop_reason, repeat_calls
import serial_lease
import orchestrator


def config():
    return {
        "modems": {"courier": {}},
        "servers": {
            "dmodem": {"repository": "D-Modem"},
            "v90modem": {"repository": "v90modem"},
            "libv90modem": {"repository": "libv90modem"},
            "binmodem": {"repository": "BinModem"},
        },
    }


def args(**extra):
    values = dict(
        modem="dmodem", server="v90modem",
        mode="v34", client_mode="auto",
        startup_timeout=60, idle_timeout=30,
        window=4096, seed=2026,
    )
    values.update(extra)
    return SimpleNamespace(**values)


class SoftwareTests(unittest.TestCase):

    def test_binmodem_peer_release_grace(self):
        from binmodem_caller import BinModemCaller
        import json
        import subprocess

        with tempfile.TemporaryDirectory() as directory:
            caller = BinModemCaller(ROOT / "unused", directory, 15060, 90, 120)
            caller.process = Mock(returncode=1)
            (Path(directory) / "caller-native.json").write_text(json.dumps({"success":False}))
            (Path(directory) / "caller.log").write_text("call ended")
            result = {"server_ready":True,"dial_uri":"sip:test@127.0.0.1:15061",
                      "error":"Answerer exited before DATA readiness"}
            with patch("binmodem_caller.stop_process") as stop:
                caller.close(result)
                caller.process.wait.assert_called_once_with(timeout=8)
                stop.assert_called_once_with(caller.process)
            self.assertTrue(result["caller_peer_release_grace_completed"])
            self.assertEqual(result["caller_returncode"], 1)
            self.assertNotIn("caller_result_error", result)
            self.assertNotIn("caller_natural_shutdown", result)

            caller.process = Mock(returncode=-15)
            caller.process.wait.side_effect = subprocess.TimeoutExpired("caller", 8)
            with patch("binmodem_caller.stop_process"):
                caller.close(result)
            self.assertFalse(result["caller_peer_release_grace_completed"])
            self.assertEqual(result["caller_returncode"], -15)

    def test_final_campaign_profiles(self):
        from capabilities import PAIR_MODES
        from dmodem_caller import DModemCaller
        from dmodem import MODES as DMODES
        from libv90modem import MODES as LMODES
        from libv90modem_caller import LibV90Caller
        from v90modem_caller import V90ModemCaller

        for pair, modes in PAIR_MODES.items():
            self.assertEqual(len(modes), len(set(modes)), pair)
        for mode, native in (("x2-symm", "X2"), ("varc", "VARC"),
                             ("varc-qam", "VARCQ"), ("varc-pcm", "VARCP")):
            self.assertEqual(DMODES[mode], native)
            self.assertEqual(DModemCaller.MODULATION_COMMANDS[mode], "AT+MS=" + native)
        for mode in ("v32terbo", "vfc", "v23c", "v23-600",
                     "v23-reverse", "v23-reverse-600"):
            self.assertIn(mode, LMODES)
            caller = LibV90Caller(ROOT / "unused", ROOT, 15060, 90, 120, mode=mode)
            self.assertEqual(caller.mode, mode)
            plan = build_software_plan(config(), args(modem="libv90modem",
                                       server="libv90modem", mode=mode))
            self.assertEqual(plan["server_mode"], mode)
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem="libv90modem",
                                    server="libv90modem", mode=mode, error_control="lapm"))
        self.assertEqual(V90ModemCaller(ROOT / "unused", ROOT, 15060, 90, 15061,
                                       mode="v91").mode, "v91")

    def test_dmodem_local_uri_avoids_legacy_dial_modifiers(self):
        from dmodem_caller import local_service_uri
        for port in (1, 5060, 65535):
            uri = local_service_uri(port)
            self.assertEqual(uri, f"sip:99@127.0.0.1:{port}")
            self.assertFalse(set(uri.upper()) & set("JKO"))
        for port in (0, 65536, -1, True, "5060"):
            with self.assertRaises(ValueError):
                local_service_uri(port)

    def test_direct_sip_uri_and_v34_aux(self):
        from software_call import software_dial_uri
        from capabilities import SUPPORTED_PAIRS
        from call_evidence import required_controls
        from v34_aux import observe
        from dmodem_caller import DModemCaller
        from dmodem import MODES
        for caller, answerer in SUPPORTED_PAIRS:
            uri = software_dial_uri(caller, answerer, 5060)
            if caller in ("dmodem","v90modem"):
                self.assertEqual(uri, "sip:99@127.0.0.1:5060")
                self.assertFalse(set(uri.upper()) & set("JKO"))
        plan = build_software_plan(config(), args(modem="dmodem",server="dmodem",
            mode="v34-aux",size=16384,error_control="auto"))
        self.assertIn("v34_aux_verified",required_controls(plan))
        self.assertEqual(MODES["v34-aux"],"34,0")
        self.assertEqual(DModemCaller.MODULATION_COMMANDS["v34-aux"],"AT+MS=34,0")
        for kwargs in ({"size":128},{"server":"binmodem"},{"error_control":"raw"}):
            options=dict(modem="dmodem",server="dmodem",mode="v34-aux",size=16384,error_control="auto")
            options.update(kwargs)
            with self.assertRaises(ValueError):
                build_software_plan(config(),args(**options))
        log="v34: data rates tx 29000 rx 29000, trellis tx 16 rx 16 states, aux channel\nv34: aux channel: 900 bits in, 0 errors\n"
        self.assertTrue(observe("CONNECT 29000",log)["verified"])
        for bad in (log.replace(", aux channel",""),log.replace("900 bits","0 bits"),
                    log.replace("0 errors","1 errors"),log+log):
            self.assertFalse(observe("CONNECT 29000",bad)["verified"])
        self.assertFalse(observe("CONNECT 2400",log)["verified"])
        self.assertFalse(observe(None,log)["verified"])

    def test_sip_port_available_on_both_transports(self):
        from software_call import free_sip_port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            occupied = busy.getsockname()[1]
            port = free_sip_port(exclude=(occupied,))
            self.assertNotEqual(port, occupied)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                tcp.bind(("127.0.0.1", port))
                tcp.listen(1)
                udp.bind(("127.0.0.1", port))
                other = free_sip_port(exclude=(port, occupied))
                self.assertNotIn(other, (port, occupied))
        # Deterministically exercise UDP rejection and excluded candidates.
        fake_tcp = Mock()
        fake_udp = Mock()
        fake_tcp.getsockname.side_effect = [("127.0.0.1", 40001), ("127.0.0.1", 40002), ("127.0.0.1", 40003)]
        fake_udp.bind.side_effect = [OSError("busy UDP"), None]
        from contextlib import nullcontext
        with patch("software_call.socket.socket", side_effect=[
            nullcontext(fake_tcp), nullcontext(fake_tcp), nullcontext(fake_udp),
            nullcontext(fake_tcp), nullcontext(fake_udp)]):
            self.assertEqual(free_sip_port(exclude=(40001,)), 40003)

    def test_classification(self):
        self.assertEqual(originator_kind(config(), "courier"), "physical")
        self.assertEqual(originator_kind(config(), "manual"), "manual")
        for name in ("dmodem", "v90modem", "libv90modem", "binmodem"):
            self.assertEqual(originator_kind(config(), name), "software")

    def test_collision(self):
        cfg = config()
        cfg["modems"]["dmodem"] = {}
        with self.assertRaises(ValueError):
            originator_kind(cfg, "dmodem")

    def test_plan(self):
        plan = build_software_plan(config(), args(size="4K", rate="16K"))
        self.assertEqual(plan["size"], 4096)
        self.assertEqual(plan["rate_bps"], 16000)
        self.assertEqual(plan["transport"], "direct_sip")
        self.assertEqual(plan["client_mode"], "v34")

    def test_v90modem_originator_plan(self):
        plan = build_software_plan(
            config(),
            args(modem="v90modem"),
        )
        self.assertEqual(plan["kind"], "software")
        self.assertEqual(plan["modem"], "v90modem")
        self.assertEqual(plan["server_name"], "v90modem")
        self.assertEqual(plan["client_mode"], "v34")

    def test_pcm_role_environment(self):
        inherited = {
            "ME_V90_ROLE": "digital",
            "ME_MODE": "v92",
            "V90_TEST_DROP_INFO0D": "1",
            "V92_TEST_UPSTREAM_QUIRKS": "1",
            "VPCM_G711_TAP_DIR": "/invalid",
            "MODEMLAB_TEST_SENTINEL": "preserved",
        }

        with patch.dict(os.environ, inherited):
            for mode in ("v90", "v92"):
                with self.subTest(mode=mode):
                    env = caller_environment(mode)

                    self.assertEqual(
                        env["ME_V90_ROLE"],
                        "analogue",
                    )

                    for key in (
                        "ME_MODE",
                        "V90_TEST_DROP_INFO0D",
                        "V92_TEST_UPSTREAM_QUIRKS",
                        "VPCM_G711_TAP_DIR",
                    ):
                        self.assertNotIn(key, env)

                    self.assertEqual(
                        env["MODEMLAB_TEST_SENTINEL"],
                        "preserved",
                    )

            env = caller_environment("v34")

            self.assertNotIn("ME_V90_ROLE", env)

            self.assertEqual(
                os.environ["ME_V90_ROLE"],
                "digital",
            )

    def test_pcm_upstream_environment(self):
        with patch.dict(
            os.environ,
            {"ME_V92_PCM_UPSTREAM": "0"},
        ):
            self.assertEqual(
                caller_environment("v92")["ME_V92_PCM_UPSTREAM"],
                "1",
            )

            for mode in ("v34", "v90"):
                self.assertNotIn(
                    "ME_V92_PCM_UPSTREAM",
                    caller_environment(mode),
                )

            self.assertEqual(
                os.environ["ME_V92_PCM_UPSTREAM"],
                "0",
            )

    def test_pcm_modes(self):
        for mode in ("v90", "v92"):
            with self.subTest(mode=mode):
                plan = build_software_plan(
                    config(),
                    args(modem="v90modem", mode=mode),
                )
                self.assertEqual(plan["server_mode"], mode)
                self.assertEqual(plan["client_mode"], mode)

    def test_pcm_mode_mismatch(self):
        with self.assertRaises(ValueError):
            build_software_plan(
                config(),
                args(
                    modem="v90modem",
                    mode="v90",
                    client_mode="v34",
                ),
            )

    def test_dmodem_answerer(self):
        for caller in ("dmodem", "v90modem"):
            with self.subTest(caller=caller):
                plan = build_software_plan(
                    config(),
                    args(
                        modem=caller,
                        server="dmodem",
                        mode="v34",
                    ),
                )

                self.assertEqual(plan["modem"], caller)
                self.assertEqual(plan["server_name"], "dmodem")
                self.assertEqual(plan["client_mode"], "v34")

    def test_dmodem_answerer_pcm(self):
        for mode in ("v90", "v92"):
            with self.subTest(mode=mode):
                plan = build_software_plan(
                    config(),
                    args(
                        modem="v90modem",
                        server="dmodem",
                        mode=mode,
                    ),
                )

                self.assertEqual(plan["modem"], "v90modem")
                self.assertEqual(plan["server_name"], "dmodem")
                self.assertEqual(plan["server_mode"], mode)
                self.assertEqual(plan["client_mode"], mode)
                self.assertEqual(plan["error_control_policy"], "auto")

        with self.assertRaises(ValueError):
            build_software_plan(
                config(),
                args(
                    modem="v90modem",
                    server="dmodem",
                    mode="v23s",
                ),
            )

    def test_libv90modem_answerer(self):
        for caller in ("dmodem", "v90modem"):
            with self.subTest(caller=caller):
                plan = build_software_plan(
                    config(),
                    args(
                        modem=caller,
                        server="libv90modem",
                        mode="v34",
                    ),
                )

                self.assertEqual(plan["modem"], caller)
                self.assertEqual(
                    plan["server_name"],
                    "libv90modem",
                )
                self.assertEqual(plan["client_mode"], "v34")

    def test_libv90modem_answerer_pcm(self):
        for mode in ("v90", "v92"):
            with self.subTest(mode=mode):
                plan = build_software_plan(
                    config(),
                    args(
                        modem="v90modem",
                        server="libv90modem",
                        mode=mode,
                    ),
                )

                self.assertEqual(plan["modem"], "v90modem")
                self.assertEqual(plan["server_name"], "libv90modem")
                self.assertEqual(plan["server_mode"], mode)
                self.assertEqual(plan["client_mode"], mode)
                self.assertEqual(plan["error_control_policy"], "auto")

        with self.assertRaises(ValueError):
            build_software_plan(
                config(),
                args(
                    modem="v90modem",
                    server="libv90modem",
                    mode="v23c",
                ),
            )

    def test_answerer_hangup_evidence(self):
        cases = (
            (
                "v90modem",
                {"data_end_reason": "no_carrier"},
                True,
            ),
            (
                "v90modem",
                {"data_end_reason": "hold_timeout"},
                False,
            ),
            (
                "dmodem",
                {
                    "hangup_observed": True,
                    "data_end_reason": "no_carrier",
                    "expected_bytes": 4096,
                },
                True,
            ),
            (
                "dmodem",
                {
                    "hangup_observed": True,
                    "data_end_reason": "no_carrier",
                    "expected_bytes": 2048,
                },
                False,
            ),
            (
                "libv90modem",
                {
                    "ack_received": True,
                    "bye_received": True,
                },
                True,
            ),
            (
                "libv90modem",
                {
                    "ack_received": True,
                    "dsp_end_reason": 3,
                },
                True,
            ),
            (
                "libv90modem",
                {
                    "ack_received": True,
                    "bye_received": False,
                    "dsp_end_reason": 2,
                },
                False,
            ),
            (
                "libv90modem",
                {
                    "ack_received": False,
                    "bye_received": True,
                },
                False,
            ),
            ("libv90modem", {}, False),
        )

        for name, result, expected in cases:
            with self.subTest(name=name, result=result):
                self.assertEqual(
                    answerer_hangup_evidence(
                        name, result, 4096,
                    ),
                    expected,
                )

    def test_binmodem_answerer(self):
        for caller in ("dmodem", "v90modem"):
            with self.subTest(caller=caller):
                plan = build_software_plan(
                    config(),
                    args(
                        modem=caller,
                        server="binmodem",
                        mode="v34",
                    ),
                )

                self.assertEqual(plan["modem"], caller)
                self.assertEqual(plan["server_name"], "binmodem")
                self.assertEqual(plan["client_mode"], "v34")

    def test_binmodem_answerer_pcm(self):
        for mode in ("v90", "v92"):
            with self.subTest(mode=mode):
                plan = build_software_plan(
                    config(),
                    args(
                        modem="v90modem",
                        server="binmodem",
                        mode=mode,
                    ),
                )

                self.assertEqual(plan["modem"], "v90modem")
                self.assertEqual(plan["server_name"], "binmodem")
                self.assertEqual(plan["server_mode"], mode)
                self.assertEqual(plan["client_mode"], mode)
                self.assertEqual(plan["error_control_policy"], "auto")

        with self.assertRaises(ValueError):
            build_software_plan(
                config(),
                args(
                    modem="v90modem",
                    server="binmodem",
                    mode="v23s",
                ),
            )

    def test_binmodem_hangup_evidence(self):
        native = {
            "termination": "call_ended",
            "connected": True,
            "success": True,
            "rx_bytes": 4096,
            "tx_bytes": 4096,
        }

        result = {
            "echo_ready_seen": True,
            "sip_socket_observed": True,
            "termination": "call_ended",
            "native_echo": native,
        }

        self.assertTrue(
            answerer_hangup_evidence(
                "binmodem", result, 4096,
            )
        )

        self.assertFalse(
            answerer_hangup_evidence(
                "binmodem", result, 65536,
            )
        )

        for termination in (
            "runtime_timeout",
            "hold_timeout",
            "echo_error",
        ):
            with self.subTest(termination=termination):
                invalid = dict(
                    result,
                    termination=termination,
                    native_echo=dict(
                        native,
                        termination=termination,
                    ),
                )

                self.assertFalse(
                    answerer_hangup_evidence(
                        "binmodem", invalid, 4096,
                    )
                )

        for key in (
            "echo_ready_seen",
            "sip_socket_observed",
            "native_echo",
        ):
            with self.subTest(missing=key):
                invalid = dict(result)
                invalid.pop(key)

                self.assertFalse(
                    answerer_hangup_evidence(
                        "binmodem", invalid, 4096,
                    )
                )

        for key in ("success", "connected"):
            with self.subTest(native_failure=key):
                invalid = dict(
                    result,
                    native_echo=dict(native, **{key: False}),
                )

                self.assertFalse(
                    answerer_hangup_evidence(
                        "binmodem", invalid, 4096,
                    )
                )

    def test_binmodem_originator(self):
        for answerer in (
            "v90modem", "binmodem", "dmodem", "libv90modem",
        ):
            plan = build_software_plan(
                config(),
                args(
                    modem="binmodem",
                    server=answerer,
                    mode="v34",
                ),
            )

            self.assertEqual(plan["modem"], "binmodem")
            self.assertEqual(plan["server_name"], answerer)

    def test_socket_dte_binary(self):
        left, right = socket.socketpair()

        try:
            port = SocketDTE(left)

            payload = bytes(range(256)) + b"+++"

            self.assertEqual(port.write(payload), len(payload))
            self.assertEqual(right.recv(4096), payload)

            right.sendall(payload)

            self.assertEqual(port.in_waiting, len(payload))
            self.assertEqual(port.read(4096), payload)
            self.assertEqual(port.in_waiting, 0)
            self.assertEqual(port.read(4096), b"")

            right.close()

            with self.assertRaises(ConnectionError):
                port.read(4096)

        finally:
            left.close()
            right.close()

    def test_libv90modem_originator(self):
        for answerer in (
            "v90modem",
            "libv90modem",
            "dmodem",
            "binmodem",
        ):
            with self.subTest(answerer=answerer):
                plan = build_software_plan(
                    config(),
                    args(
                        modem="libv90modem",
                        server=answerer,
                        mode="v34",
                    ),
                )

                self.assertEqual(plan["modem"], "libv90modem")
                self.assertEqual(plan["server_name"], answerer)
                self.assertEqual(plan["client_mode"], "v34")

    def test_libv90modem_pcm_originator_matrix(self):
        for answerer in (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        ):
            for mode in ("v90", "v92"):
                with self.subTest(
                    answerer=answerer,
                    mode=mode,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem="libv90modem",
                            server=answerer,
                            mode=mode,
                        ),
                    )

                    self.assertEqual(
                        plan["modem"], "libv90modem"
                    )
                    self.assertEqual(
                        plan["server_name"], answerer
                    )
                    self.assertEqual(
                        plan["server_mode"], mode
                    )
                    self.assertEqual(
                        plan["client_mode"], mode
                    )

    def test_libv90modem_caller_mode_parameter(self):
        from libv90modem_caller import LibV90Caller

        for mode in ("v34", "v90", "v92"):
            caller = LibV90Caller(
                ROOT / "unused",
                ROOT,
                15060,
                90,
                120,
                mode=mode,
            )

            self.assertEqual(caller.mode, mode)

        with self.assertRaises(ValueError):
            LibV90Caller(
                ROOT / "unused",
                ROOT,
                15060,
                90,
                120,
                mode="unsupported",
            )

    def test_complete_v34_software_matrix(self):
        backends = (
            "v90modem",
            "dmodem",
            "libv90modem",
            "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem=caller,
                            server=answerer,
                            mode="v34",
                        ),
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["transport"], "direct_sip",
                    )
                    self.assertEqual(
                        plan["modem"], caller,
                    )
                    self.assertEqual(
                        plan["server_name"], answerer,
                    )
                    self.assertEqual(
                        plan["server_mode"], "v34",
                    )
                    self.assertEqual(
                        plan["client_mode"], "v34",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_binmodem_pcm_originator_matrix(self):
        for answerer in (
            "v90modem",
            "dmodem",
            "libv90modem",
            "binmodem",
        ):
            for mode in ("v90", "v92"):
                with self.subTest(
                    answerer=answerer,
                    mode=mode,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem="binmodem",
                            server=answerer,
                            mode=mode,
                        ),
                    )

                    self.assertEqual(
                        plan["modem"], "binmodem"
                    )
                    self.assertEqual(
                        plan["server_name"], answerer
                    )
                    self.assertEqual(
                        plan["server_mode"], mode
                    )
                    self.assertEqual(
                        plan["client_mode"], mode
                    )

    def test_binmodem_caller_mode_parameter(self):
        from binmodem_caller import BinModemCaller

        for mode in ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v32terbo", "v34", "v90", "v92"):
            caller = BinModemCaller(
                ROOT / "unused",
                ROOT,
                15060,
                90,
                120,
                mode=mode,
            )

            self.assertEqual(caller.mode, mode)

            expected = {
                "v22bis": "V22B",
                "v22-1200": "V22B,0,1200,1200",
                "v32bis": "V32B",
                "v32terbo": "V32T",
            }.get(mode, mode.upper())

            self.assertEqual(caller.native_mode, expected)

        with self.assertRaises(ValueError):
            BinModemCaller(
                ROOT / "unused",
                ROOT,
                15060,
                90,
                120,
                mode="unsupported",
            )

    def test_answerer_release_grace_completed(self):
        server = Mock()
        server.process.poll.return_value = None
        server.wait.return_value = True

        result = {
            "caller_sip_bye_confirmed": True,
            "success": False,
        }

        finish_software_answerer(server, result)

        server.wait.assert_called_once_with(timeout=20)
        server.stop.assert_not_called()

        self.assertTrue(
            result["answerer_release_grace_completed"]
        )

        # Successful finalization does not turn a failed
        # modem negotiation into a successful call.
        self.assertFalse(result["success"])

    def test_answerer_release_grace_timeout(self):
        server = Mock()
        server.process.poll.return_value = None
        server.wait.return_value = False

        result = {
            "caller_sip_bye_confirmed": True,
        }

        finish_software_answerer(server, result)

        server.wait.assert_called_once_with(timeout=20)

        server.stop.assert_called_once_with(
            "software_cleanup",
            grace=20,
        )

        self.assertFalse(
            result["answerer_release_grace_completed"]
        )

    def test_answerer_cleanup_without_confirmed_bye(self):
        server = Mock()
        server.process.poll.return_value = None

        result = {
            "caller_sip_bye_confirmed": False,
        }

        finish_software_answerer(server, result)

        server.wait.assert_not_called()

        server.stop.assert_called_once_with(
            "software_cleanup",
            grace=20,
        )

        self.assertNotIn(
            "answerer_release_grace_completed",
            result,
        )

    def test_answerer_grace_after_native_caller_exit(self):
        server = Mock()
        server.process.poll.return_value = None
        server.wait.return_value = True

        result = {
            "caller": "dmodem",
            "server_ready": True,
            "dial_uri": "sip:test@127.0.0.1:15060",
            "caller_returncode": 0,
            "success": False,
        }

        finish_software_answerer(server, result)

        server.wait.assert_called_once_with(timeout=20)
        server.stop.assert_not_called()

        self.assertTrue(
            result["answerer_release_grace_completed"]
        )

        self.assertEqual(
            result["answerer_release_grace_reason"],
            "caller_stopped_after_dial",
        )

        self.assertFalse(result["success"])

    def test_answerer_grace_after_native_caller_timeout(self):
        server = Mock()
        server.process.poll.return_value = None
        server.wait.return_value = False

        result = {
            "server_ready": True,
            "dial_uri": "sip:test@127.0.0.1:15060",
            "caller_returncode": 1,
            "success": False,
        }

        finish_software_answerer(server, result)

        server.wait.assert_called_once_with(timeout=20)
        server.stop.assert_called_once_with(
            "software_cleanup", grace=20,
        )

        self.assertFalse(
            result["answerer_release_grace_completed"]
        )

    def test_answerer_cleanup_before_dial(self):
        server = Mock()
        server.process.poll.return_value = None

        result = {
            "server_ready": True,
            "caller_returncode": 1,
        }

        finish_software_answerer(server, result)

        server.wait.assert_not_called()

        server.stop.assert_called_once_with(
            "software_cleanup", grace=20,
        )

    def test_native_software_ec_policy(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        modes = (
            "v21", "v22bis", "v32",
            "v32bis", "v32terbo",
            "v34", "v90", "v91", "v92",
        )

        for backend in backends:
            for mode in modes:
                with self.subTest(
                    backend=backend, mode=mode,
                ):
                    expected = (
                        "raw"
                        if backend == "v90modem"
                        and mode == "v21"
                        else "auto"
                    )

                    self.assertEqual(
                        native_software_ec_policy(
                            backend, mode,
                        ),
                        expected,
                    )

    def test_v21_readiness_profile(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                expected = (
                    caller == "libv90modem"
                    or "v90modem" in (caller, answerer)
                )

                self.assertEqual(
                    requires_answerer_data_ready(
                        caller, answerer, "v21",
                    ),
                    expected,
                )

                for mode in (
                    "v22bis", "v32bis", "v34",
                    "v90", "v92",
                ):
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, mode,
                        )
                    )

    def test_v21_raw_profile_rejects_other_modes(self):
        from v90modem_caller import V90ModemCaller

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="v34",
        )

        with self.assertRaises(ValueError):
            caller.configure_v21_raw()

        self.assertIsNone(caller.native_ec)

    def test_answerer_data_ready_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            child = root / "server"
            child.mkdir()

            live = child / "call"
            live.mkdir()

            native = live / "server.log"
            console = root / "server-console.log"

            server = SimpleNamespace(
                directory=child,
                log=console,
                process=Mock(),
            )

            server.process.poll.return_value = None

            cases = (
                (
                    "v90modem", console,
                    b"[OK] Binary echo active",
                ),
                (
                    "dmodem", console,
                    b"[OK] Bounded binary echo active: 256 bytes",
                ),
                (
                    "binmodem", native,
                    b"[   6.71] modem: Data",
                ),
                (
                    "libv90modem", native,
                    b"MODEMLAB_EC_PROTOCOL raw",
                ),
            )

            for backend, path, marker in cases:
                with self.subTest(backend=backend):
                    path.write_bytes(marker + b"\\n")

                    evidence = wait_answerer_data(
                        server, backend, 1,
                    )

                    self.assertEqual(
                        evidence["backend"], backend,
                    )

                    self.assertEqual(
                        evidence["source"], str(path),
                    )

    def test_library_lapm_answerer_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = root / "call"
            live.mkdir()
            log = live / "server.log"
            server = SimpleNamespace(directory=root, process=Mock())
            server.process.poll.return_value = None
            log.write_bytes(b"MODEMLAB_EC_PROTOCOL raw\n")
            with self.assertRaisesRegex(RuntimeError, "DATA readiness timeout"):
                wait_answerer_data(server, "libv90modem", 0.01, library_policy="lapm")
            log.write_bytes(b"MODEMLAB_EC_PROTOCOL lapm\n")
            evidence = wait_answerer_data(server, "libv90modem", 1, library_policy="lapm")
            self.assertEqual(evidence["marker"], "MODEMLAB_EC_PROTOCOL lapm")

    def test_answerer_data_rejects_startup_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = root / "call"
            live.mkdir()

            (live / "server.log").write_text(
                "MODEMLAB_ECHO_READY\\n"
                "SIP socket active\\n"
            )

            server = SimpleNamespace(
                directory=root,
                process=Mock(),
            )

            server.process.poll.return_value = None

            with self.assertRaisesRegex(
                RuntimeError, "DATA readiness timeout",
            ):
                wait_answerer_data(
                    server, "binmodem", 0.01,
                )

    def test_answerer_data_exited(self):
        server = Mock()
        server.process.poll.return_value = 1

        with self.assertRaisesRegex(
            RuntimeError, "exited before DATA",
        ):
            wait_answerer_data(
                server, "binmodem", 1,
            )

    def test_answerer_data_unsupported_backend(self):
        with self.assertRaises(ValueError):
            wait_answerer_data(Mock(), "unknown", 1)

    def test_answerer_data_ambiguous_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            for name in ("first", "second"):
                path = root / name
                path.mkdir()

                (path / "server.log").write_text(
                    "modem: Data"
                )

            server = SimpleNamespace(
                directory=root,
                process=Mock(),
            )

            server.process.poll.return_value = None

            with self.assertRaisesRegex(
                RuntimeError, "Ambiguous",
            ):
                wait_answerer_data(
                    server, "binmodem", 1,
                )

    def test_answerer_already_finished(self):
        server = Mock()
        server.process.poll.return_value = 1

        result = {
            "caller_sip_bye_confirmed": True,
        }

        finish_software_answerer(server, result)

        server.wait.assert_not_called()
        server.stop.assert_not_called()

        finish_software_answerer(None, result)

    def test_v92_moh_configuration(self):
        import v92_profiles as v

        for requester in ("caller", "answerer"):
            for decision in ("grant", "deny"):
                profile = f"moh-{requester}-{decision}"

                for role in ("caller", "answerer"):
                    env = {
                        "DSP_V92_MOH_REQ": "123:99",
                        "DSP_V92_MOH": "15",
                    }

                    settings = v.configure(profile, role, env)

                    self.assertEqual(
                        "DSP_V92_MOH_REQ" in settings,
                        role == requester,
                    )

                    if role == requester:
                        self.assertEqual(
                            env["DSP_V92_MOH_REQ"], "3000:5"
                        )
                    else:
                        self.assertNotIn("DSP_V92_MOH_REQ", env)

                    self.assertEqual(
                        env["DSP_V92_MOH"],
                        "5" if role != requester
                        and decision == "grant" else "0",
                    )

    def test_v92_moh_evidence(self):
        import v92_profiles as v

        profile = "moh-caller-grant"

        caller = (
            "v34: V.92 connect 41333/56000\n"
            "v34: retrain: modem-on-hold request\n"
            "v34: MHack, T1 60 s: the remote on hold for 5 s\n"
            "v34: V.92 back from hold, 41333/56000\n"
        )

        answerer = (
            "v34: V.92 connect 56000/41333\n"
            "v34: MHreq: MHack (on hold)\n"
            "v34: V.92 back from hold, 56000/41333\n"
        )

        self.assertTrue(
            v.observe(profile, "caller", caller)["verified"]
        )

        self.assertTrue(
            v.observe(profile, "answerer", answerer)["verified"]
        )

        failed = v.observe(
            profile, "caller",
            caller.split("v34: V.92 back from hold")[0],
        )

        self.assertTrue(failed["negotiated"])
        self.assertFalse(failed["resumed_v92"])
        self.assertFalse(failed["verified"])

        self.assertFalse(
            v.observe(
                profile, "answerer",
                answerer.replace(
                    "back from hold, 56000/41333",
                    "back from hold, 56000/32000",
                ),
            )["verified"]
        )

    def test_sip_media_options(self):
        import srtp_policy as sip

        for mode in ("v34", "clear"):
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode=mode, error_control="lapm",
                    sip_red=3, sip_jitter=120,
                )
            )
            self.assertEqual(
                plan["sip_media"],
                {"SIP_RED": "3", "SIP_JITTER": "120"},
            )

        for options in (
            {"sip_red": 4},
            {"sip_jitter": 19},
            {"sip_jitter": 1001},
        ):
            with self.assertRaises(ValueError):
                sip.media_options(
                    args(**options), "dmodem", "dmodem",
                    "v34", "lapm",
                )

        log = (
            "audio: 0 ms lost (played as silence), "
            "0 packets recovered from redundancy, "
            "100 sent with it (RFC 2198)"
        )
        self.assertTrue(sip.observe_red(log)["verified"])
        self.assertFalse(sip.observe_red(log.replace(
            "100 sent", "0 sent"
        ))["verified"])
        self.assertFalse(sip.observe_red("")["verified"])

    def test_srtp_policy(self):
        import srtp_policy

        for mode in ("v34", "clear"):
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode=mode, error_control="lapm",
                    srtp=True,
                )
            )
            self.assertTrue(plan["srtp"])

        for caller, answerer, mode, policy in (
            ("dmodem", "binmodem", "v34", "lapm"),
            ("dmodem", "dmodem", "v92", "auto"),
            ("dmodem", "dmodem", "clear", "raw"),
        ):
            with self.assertRaises(ValueError):
                srtp_policy.validate(
                    True, caller, answerer, mode, policy
                )

        self.assertFalse(
            srtp_policy.validate(
                False, "dmodem", "binmodem", "v34", "auto"
            )
        )

        log = "sip: call 1: SRTP, AES_CM_128_HMAC_SHA1_80"
        self.assertTrue(srtp_policy.observe(log)["verified"])
        self.assertFalse(
            srtp_policy.observe("SRTP: not in this build")["verified"]
        )
        self.assertFalse(
            srtp_policy.observe("RTP/AVP")["verified"]
        )

    def test_v92_training_profiles(self):
        import v92_profiles as v

        for profile in v.CHOICES:
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode="v92", error_control="auto",
                    v92_training=profile,
                )
            )
            self.assertEqual(plan["v92_training"], profile)

            for role in ("caller", "answerer"):
                env = {"DSP_V92_FPE": "999", "OTHER": "keep"}
                settings = v.configure(profile, role, env)
                self.assertEqual(env["OTHER"], "keep")

                if profile == "auto":
                    self.assertEqual(settings, {})
                    self.assertEqual(env["DSP_V92_FPE"], "999")
                    continue

                self.assertEqual(
                    env["DSP_V92_SHORT2"],
                    "0" if profile == "full" else "1",
                )
                self.assertEqual(
                    env["DSP_V92_QC"],
                    "1" if profile == "quick" else "0",
                )
                self.assertEqual(
                    "DSP_V92A_FPE" in env,
                    profile == "fpe-caller" and role == "caller",
                )
                self.assertEqual(
                    "DSP_V92_FPE" in env,
                    profile == "fpe-answerer" and role == "answerer",
                )

        with self.assertRaises(ValueError):
            v.validate(
                "quick", "dmodem", "binmodem", "v92",
                "auto", "auto", "off", "off",
            )

    def test_v92_training_evidence(self):
        import v92_profiles as v

        full = "v34: V.92 connect 41333/56000"
        short = full + "\nv34: V.92 short phase 2"
        quick = short + (
            "\nv34: V.92 QCA1d: quick connect"
            "\nv34: V.92 ANSpcm: TONEq"
        )

        self.assertTrue(v.observe("full", "caller", full)["verified"])
        self.assertTrue(v.observe("short", "caller", short)["verified"])
        self.assertTrue(v.observe("quick", "caller", quick)["verified"])
        self.assertFalse(v.observe("quick", "caller", short)["verified"])

        digital = short + "\nv92: fast parameter exchange 1 done"
        analogue = short + "\nv34: V.92 fast parameter exchange done"

        self.assertTrue(
            v.observe("fpe-caller", "answerer", digital)["verified"]
        )
        self.assertTrue(
            v.observe("fpe-answerer", "caller", analogue)["verified"]
        )
        self.assertFalse(
            v.observe("fpe-caller", "answerer", short)["verified"]
        )

    def test_etc_profiles(self):
        from etc_profiles import (
            configure_etc, factory_command,
            verify_etc_connect, validate_etc,
        )

        for profile in ("off", "landline", "cellular"):
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode="v32bis", error_control="auto",
                    etc=profile,
                )
            )
            self.assertEqual(plan["etc"], profile)

        for profile, role, command, s116 in (
            ("landline", "caller", None, 0),
            ("landline", "answerer", "AT&F6", 176),
            ("cellular", "caller", "AT&F5", 238),
            ("cellular", "answerer", "AT&F6", 176),
        ):
            self.assertEqual(factory_command(profile, role), command)

            result = configure_etc(
                profile, role,
                lambda text: [str(s116)] if text == "ATS116?" else ["OK"]
            )
            self.assertTrue(result["configuration_verified"])

        verify_etc_connect("landline", "CONNECT 14400/LAPM/ZSTD")
        verify_etc_connect("cellular", "CONNECT 12000/LAPM/ETC/ZSTD")

        with self.assertRaises(RuntimeError):
            verify_etc_connect("cellular", "CONNECT 14400/LAPM")

        with self.assertRaises(RuntimeError):
            configure_etc("cellular", "caller", lambda text: ["0"])

        for mode, policy in (
            ("v34", "auto"), ("v32bis", "raw"),
        ):
            with self.assertRaises(ValueError):
                validate_etc(
                    "cellular", "dmodem", "dmodem", mode,
                    policy, "auto", "off",
                )

    def test_etc_native_evidence(self):
        from etc_profiles import observe_etc

        log = "ec: XID command: compression 3, k 15/15, N401 64/64."
        tone = "\nETC: the caller's 1500 Hz tone, ETC on"

        self.assertTrue(
            observe_etc("cellular", "caller", log)["verified"]
        )
        self.assertFalse(
            observe_etc("cellular", "answerer", log)["verified"]
        )
        self.assertTrue(
            observe_etc("cellular", "answerer", log + tone)["verified"]
        )
        self.assertFalse(
            observe_etc(
                "cellular", "answerer",
                log.replace("64/64", "128/128") + tone,
            )["verified"]
        )
        self.assertFalse(
            observe_etc("landline", "answerer", log + tone)["verified"]
        )

    def test_mnp10_planning_and_configuration(self):
        from mnp10 import configure_mnp10, validate_mnp10

        for profile, policy, compression in (
            ("native", "mnp", "none"),
            ("upgrade", "auto", "auto"),
        ):
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode="v34", error_control=policy,
                    compression=compression,
                    mnp10=profile,
                )
            )

            self.assertEqual(plan["mnp10"], profile)

            values = {}

            def command(text):
                if "=" in text:
                    name, value = text.split("=", 1)
                    values[name] = value
                elif text.endswith("?"):
                    name = text[:-1]
                    value = values[name]
                    if name.startswith("ATS"):
                        return [value]
                    return [name[2:] + ": " + value]
                return ["OK"]

            applied = configure_mnp10(profile, command)
            self.assertTrue(applied["configuration_verified"])
            self.assertEqual(values["ATS113"], "3")
            self.assertEqual(values["ATS114"], "0")
            self.assertEqual(
                values["AT+ES"],
                "4,4,6" if profile == "native" else "3,2,4",
            )

        for profile, caller, policy, compression in (
            ("native", "binmodem", "mnp", "none"),
            ("native", "dmodem", "mnp", "mnp5"),
            ("upgrade", "dmodem", "lapm", "none"),
        ):
            with self.assertRaises(ValueError):
                validate_mnp10(
                    profile, caller, "dmodem",
                    "v34", policy, compression,
                )

    def test_mnp10_native_evidence(self):
        from mnp10 import observe_mnp10

        log = "\n".join((
            "mnp10: agreed: 01 02 03 04.",
            "mnp10: 36 rungs, on 0 (V.34 33600).",
            "mnp: 291 LTs sent (0 again), 290 received.",
        ))

        upgrade = "mnp: upgraded from V.42 (initiator).\n" + log

        self.assertTrue(observe_mnp10("native", log)["verified"])
        self.assertFalse(observe_mnp10("upgrade", log)["verified"])
        self.assertTrue(observe_mnp10("upgrade", upgrade)["verified"])
        self.assertFalse(observe_mnp10("native", upgrade)["verified"])

        self.assertFalse(
            observe_mnp10("native", "CONNECT 33600/MNP")["verified"]
        )

        self.assertFalse(
            observe_mnp10(
                "native", log.replace("290 received", "0 received")
            )["verified"]
        )

    def test_mnp_adc_profiles(self):
        from compression import (
            configure_compression,
            verify_compression,
            validate_compression,
        )
        from error_control import (
            ES, physical_commands, validate_server_policy,
        )

        self.assertEqual(ES["mnp"], "4,4,6")

        cases = (
            ("mnp", "none", "CONNECT 33600/MNP"),
            ("mnp", "mnp5", "CONNECT 33600/MNP/MNP5"),
            ("mnp", "mnp7", "CONNECT 33600/MNP/MNP7"),
            ("mnp", "v42bis", "CONNECT 33600/MNP/V42bis"),
            ("lapm", "adc", "CONNECT 33600/LAPM/ADC"),
        )

        for policy, profile, connect in cases:
            plan = build_software_plan(
                config(), args(
                    modem="dmodem", server="dmodem",
                    mode="v34", error_control=policy,
                    compression=profile,
                )
            )

            self.assertEqual(plan["compression"], profile)

            for role in ("caller", "answerer"):
                registers = {}
                parameters = {}

                def command(text):
                    if text.startswith("ATS"):
                        body = text[3:]
                        if "=" in body:
                            key, value = body.split("=", 1)
                            registers[key] = value
                        elif body.endswith("?"):
                            return [registers[body[:-1]]]
                    elif text.startswith("AT+"):
                        body = text[3:]
                        if "=" in body:
                            key, value = body.split("=", 1)
                            parameters[key] = value
                        elif body.endswith("?"):
                            key = body[:-1]
                            return [f"+{key}: {parameters[key]}"]

                    return ["OK"]

                applied = configure_compression(
                    profile, command, policy, role
                )

                self.assertTrue(applied["configuration_verified"])

                if policy == "mnp":
                    self.assertEqual(registers["113"], "0")
                    self.assertEqual(
                        registers["114"],
                        "1" if profile == "v42bis" else "0"
                    )
                else:
                    self.assertEqual(registers["46"], "138")
                    self.assertEqual(
                        parameters["DS"].split(",")[0],
                        "3" if role == "caller" else "0"
                    )
                    self.assertEqual(
                        parameters["DS44"].split(",")[0],
                        "0" if role == "caller" else "3"
                    )

            self.assertTrue(
                verify_compression(profile, connect, policy)["verified"]
            )

            with self.assertRaises(RuntimeError):
                verify_compression(
                    profile, "CONNECT 33600/NONE", policy
                )

        for policy, profile in (
            ("mnp", "auto"), ("mnp", "adc"),
            ("mnp", "v44"), ("lapm", "mnp5"), ("lapm", "mnp7"),
        ):
            with self.assertRaises(ValueError):
                validate_compression(
                    profile, "dmodem", "dmodem", "v34", policy
                )

        with self.assertRaises(ValueError):
            physical_commands({
                "profile": "usr-courier",
                "error_control_policy": "mnp",
            })

        # The new native BinModem integration accepts these MNP modes.
        for mode in ("v22-1200", "v22bis", "v32", "v32bis", "v34"):
            self.assertEqual(validate_server_policy("binmodem", "mnp", mode), "mnp")
        for mode in ("v21", "b103", "v90", "hst"):
            with self.assertRaises(ValueError):
                validate_server_policy("binmodem", "mnp", mode)

    def test_library_cleardown(self):
        import library_recovery as recovery
        for mode in recovery.MODES:
            plan = build_software_plan(config(), args(
                modem="libv90modem", server="libv90modem", mode=mode,
                error_control="lapm", library_cleardown=True))
            self.assertTrue(plan["library_cleardown"])
        for caller, answerer, policy in (("dmodem", "dmodem", "lapm"),
                                         ("libv90modem", "libv90modem", "auto")):
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem=caller, server=answerer,
                    mode="v34", error_control=policy, library_cleardown=True))
        log = ("MODEMLAB_CLEARDOWN_REQUEST\nMODEMLAB_CLEARDOWN_LAPM_RELEASE\n"
               "MODEMLAB_CLEARDOWN_LAPM_DRAINED\nMODEMLAB_CLEARDOWN_RETURN 0\n"
               "MODEMLAB_CLEARDOWN_OURS\n")
        self.assertTrue(recovery.observe_cleardown(log)["verified"])
        self.assertFalse(recovery.observe_cleardown(log.replace("RETURN 0", "RETURN -1"))["verified"])
        self.assertFalse(recovery.observe_cleardown(log.replace("LAPM_DRAINED", "LAPM_MISSING"))["verified"])
        self.assertFalse(recovery.observe_cleardown("\n".join(reversed(log.splitlines())))["verified"])

    def test_library_recovery(self):
        import library_recovery as recovery
        for mode in recovery.MODES:
            for action in ("retrain", "renegotiate"):
                plan = build_software_plan(config(), args(
                    modem="libv90modem", server="libv90modem", mode=mode,
                    error_control="lapm", size=8192, library_recovery=action))
                self.assertEqual(plan["library_recovery"], action)
                log = (f"MODEMLAB_RECOVERY_REQUEST {action} rx=1024\n"
                       "DATA STOPPED\nMODEMLAB_RECOVERY_RETURN 0\nDATA MOVING\n"
                       "MODEMLAB_RECOVERY_RESUMED rx=1024\nSTATS rx=8192 tx=8192\n")
                self.assertTrue(recovery.observe(action, log, answerer=True)["verified"])
                for broken in (log.replace("RETURN 0", "RETURN -1"),
                               log.replace("DATA MOVING", "RATES"),
                               log.replace("STATS rx=8192", "STATS rx=1200"),
                               log.replace("REQUEST", "IGNORED")):
                    self.assertFalse(recovery.observe(action, broken, answerer=True)["verified"])
                self.assertTrue(recovery.observe(action, "DATA STOPPED\nDATA MOVING\nSTATS rx=8192 tx=8192", answerer=False)["verified"])
        for caller, answerer, mode, policy, size in (
                ("dmodem", "dmodem", "v34", "lapm", 8192),
                ("libv90modem", "libv90modem", "v34", "auto", 8192),
                ("libv90modem", "libv90modem", "v34", "lapm", 4096)):
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem=caller, server=answerer,
                    mode=mode, error_control=policy, size=size, library_recovery="retrain"))

    def test_library_public_options(self):
        import library_options as lo
        from call_evidence import required_controls
        names={"v34":"V.34","v90":"V.90","v92":"V.92","x2":"x2","k56":"K56flex","vfc":"V.FC",
               "v32bis":"V.32bis","v32terbo":"V.32bis","v23c":"V.23",
               "v21":"V.21","b103":"b103","v22bis":"V.22bis","v22-1200":"V.22","v32":"V.32","hst":"HST","hst-xid":"HST"}
        for option,(_,target,modes) in lo.OPTIONS.items():
            for mode in modes:
                from capabilities import PAIR_MODES
                self.assertEqual(lo.validate([option],"libv90modem","libv90modem",mode),[option])
                if mode in PAIR_MODES[("libv90modem","libv90modem")]:
                    plan=build_software_plan(config(),args(modem="libv90modem",server="libv90modem",
                        mode=mode,library_option=[option],error_control="auto"))
                    self.assertEqual(plan["library_options"],[option])
                    self.assertIn("library_options_verified",required_controls(plan))
                for role in ("caller","answerer"):
                    mask=lo.mask([option],role)
                    self.assertEqual(bool(mask),target in ("both",role) or (option=="k56-v1-no-trn1b" and role=="caller"))
                    rate=16800 if mode=="v32terbo" else 2400
                    log=f"MODEMLAB_LIBRARY_OPTIONS {role} requested=0x{mask:x} configured=0x{mask:x}\nCONNECT {rate}/{rate} {names[mode]}\n"
                    if mode=="v32terbo":
                        self.assertFalse(lo.observe([option],role,log.replace("16800","14400"),mode)["verified"])
                    if option=="k56-v1-no-trn1b":
                        self.assertEqual(mask,0x40000 if role=="caller" else 0x1040000)
                    self.assertTrue(lo.observe([option],role,log,mode)["verified"])
                    self.assertFalse(lo.observe([option],role,log.replace("CONNECT","FALLBACK"),mode)["verified"])
                    self.assertFalse(lo.observe([option],role,log.replace("requested=","wrong="),mode)["verified"])
        for values,mode in ((["no-qc"],"v34"),(["no-qc","no-qc"],"v92"),
                            (["k56-v1","k56-v1-no-trn1b"],"k56")):
            with self.assertRaises(ValueError):
                lo.validate(values,"libv90modem","libv90modem",mode)
        # Mixed calls can configure the actual library endpoint, but never
        # send a library-only switch to a different modem implementation.
        self.assertEqual(lo.validate(["no-qc"],"binmodem","libv90modem","v92"),["no-qc"])
        self.assertEqual(lo.validate(["click-reneg"],"libv90modem","binmodem","v90"),["click-reneg"])
        with self.assertRaises(ValueError):
            lo.validate(["no-qc"],"libv90modem","binmodem","v92")
        with self.assertRaises(ValueError):
            lo.validate(["decision-events"],"binmodem","dmodem","v34")

    def test_library_compression_profiles(self):
        from compression import observe_library_compression
        from libv90modem_caller import LibV90Caller
        for mode in ("v34", "v90", "v92"):
            for profile, alg, enabled in (("none", "none", 0),
                                          ("v42bis", "V.42bis", 1),
                                          ("v44", "V.44", 1)):
                plan = build_software_plan(config(), args(
                    modem="libv90modem", server="libv90modem", mode=mode,
                    error_control="lapm", compression=profile))
                self.assertEqual(plan["compression"], profile)
                caller = LibV90Caller(ROOT / "unused", ROOT, 15060, 90, 120, mode=mode)
                caller.configure_compression(profile, "lapm")
                caller.configure_native_ec("lapm")
                self.assertEqual((caller.compression, caller.ec_policy), (profile, "lapm"))
                log = (f"MODEMLAB_COMPRESSION_APPLIED {profile}\n"
                       "MODEMLAB_EC_PROTOCOL lapm\n"
                       f"EC state=CONNECTED reason=0 compression={alg} tx={enabled} rx={enabled} window=15/15")
                self.assertTrue(observe_library_compression(profile, log)["verified"])
                self.assertFalse(observe_library_compression(profile, log.replace("CONNECTED", "ESTABLISH"))["verified"])
                self.assertFalse(observe_library_compression(profile, log.replace("PROTOCOL lapm", "PROTOCOL raw"))["verified"])
                self.assertFalse(observe_library_compression(profile, log.replace("COMPRESSION_APPLIED", "COMPRESSION_REQUESTED"))["verified"])
        for mode, policy, profile in (("v34", "auto", "v44"), ("v34", "lapm", "zstd"),
                                      ("v23c", "lapm", "none")):
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem="libv90modem", server="libv90modem",
                    mode=mode, error_control=policy, compression=profile))

    def test_mnp7_is_not_mnp5(self):
        from compression import configure_compression, verify_compression
        commands = []
        def at(command):
            commands.append(command)
            return ["0"] if command.endswith("?") else ["OK"]
        result = configure_compression("mnp7", at, "mnp")
        self.assertEqual(result["settings"], {"S113": 0, "S114": 0, "%C": 1})
        self.assertIn("AT%C1", commands)
        self.assertTrue(verify_compression("mnp7", "CONNECT 33600/MNP/MNP7", "mnp")["verified"])
        for requested, actual in (("mnp7", "MNP5"), ("mnp5", "MNP7")):
            with self.assertRaises(RuntimeError):
                verify_compression(requested, "CONNECT 33600/MNP/" + actual, "mnp")

    def test_compression_planning(self):
        from compression import CHOICES

        for profile in CHOICES:
            plan = build_software_plan(
                config(),
                args(
                    modem="dmodem", server="dmodem",
                    mode="v34",
                    error_control="mnp" if profile in ("mnp5", "mnp7") else "lapm",
                    compression=profile,
                ),
            )
            self.assertEqual(plan["compression"], profile)

    def test_compression_rejects_unsupported_routes(self):
        from compression import validate_compression

        for caller, answerer, mode, policy in (
            ("dmodem", "binmodem", "v34", "lapm"),
            ("binmodem", "dmodem", "v34", "lapm"),
            ("dmodem", "dmodem", "v34", "raw"),
            ("dmodem", "dmodem", "v34", "auto"),
            ("dmodem", "dmodem", "v32bis", "lapm"),
        ):
            with self.assertRaises(ValueError):
                validate_compression(
                    "v44", caller, answerer, mode, policy
                )

    def test_binmodem_link_profiles(self):
        import bin_link
        from call_evidence import required_controls
        for mode in bin_link.MODES:
            for policy,profile,cls,protocol,algorithm in (
                ("lapm","none",None,"V.42, FCS-16","none"),
                ("lapm","v42bis",None,"V.42, FCS-32","V.42bis"),
                ("lapm","v44",None,"V.42, FCS-16","V.44"),
                ("mnp","none",2,"MNP 2","none"),
                ("mnp","none",3,"MNP 3","none"),
                ("mnp","none",4,"MNP 4","none"),
                ("mnp","mnp5",4,"MNP 5","MNP 5"),
            ):
                plan=build_software_plan(config(),args(modem="binmodem",server="binmodem",
                    mode=mode,error_control=policy,compression=profile,bin_mnp_class=cls))
                self.assertEqual(plan["bin_mnp_class"],cls)
                self.assertIn("bin_link_verified",required_controls(plan))
                self.assertIn("compression_verified",required_controls(plan))
                log=f"MODEMLAB_BIN_LINK_CONFIG {policy} {profile} {cls or 0}\n"
                native={"connected":True,"error_control":protocol,"compression":algorithm}
                self.assertTrue(bin_link.observe(profile,policy,cls,native,log)["verified"])
                self.assertFalse(bin_link.observe(profile,policy,cls,native,"")["verified"])
                self.assertFalse(bin_link.observe(profile,policy,cls,dict(native,compression="unknown"),log)["verified"])
                self.assertFalse(bin_link.observe(profile,policy,cls,dict(native,error_control="off"),log)["verified"])
        for policy,profile,cls in (("lapm","v44",2),("mnp","mnp5",2),("mnp","v44",4),("mnp","auto",4)):
            with self.assertRaises(ValueError):
                build_software_plan(config(),args(modem="binmodem",server="binmodem",mode="v34",
                    error_control=policy,compression=profile,bin_mnp_class=cls))

    def test_compression_configuration(self):
        from compression import (
            PROFILES, configure_compression,
        )

        for name, expected in PROFILES.items():
            values = {}
            commands = []

            def command(text):
                commands.append(text)
                if text.startswith("AT+") and "=" in text:
                    key, value = text[3:].split("=", 1)
                    values[key] = value
                elif text.startswith("AT+") and text.endswith("?"):
                    key = text[3:-1]
                    return [f"+{key}: {values[key]}"]
                return ["OK"]

            result = configure_compression(name, command)

            self.assertTrue(result["configuration_verified"])
            self.assertEqual(
                tuple(
                    int(values[k].split(",")[0])
                    for k in ("DS", "DS44", "DSZ")
                ),
                expected,
            )
            self.assertIn(r"AT\V1", commands)

        with self.assertRaises(RuntimeError):
            configure_compression("v44", lambda text: ["OK"])

        self.assertIsNone(
            configure_compression(
                "auto", lambda text: self.fail(text)
            )
        )

    def test_compression_connect_evidence(self):
        from compression import verify_compression

        for name, connect in (
            ("none", "CONNECT 33600/LAPM"),
            ("v42bis", "CONNECT 33600/LAPM/V42bis"),
            ("v44", "CONNECT 33600/LAPM/V44"),
            ("zstd", "CONNECT 33600/LAPM/ZSTD"),
        ):
            result = verify_compression(name, connect)
            self.assertTrue(result["verified"])

        for name, connect in (
            ("none", "CONNECT 33600/LAPM/ZSTD"),
            ("v44", "CONNECT 33600/LAPM/V42bis"),
            ("v42bis", "CONNECT 33600/LAPM"),
            ("zstd", "CONNECT 33600"),
            ("none", "CONNECT 33600"),
        ):
            with self.assertRaises(RuntimeError):
                verify_compression(name, connect)

    def test_library_pcm_profiles(self):
        from library_pcm import PROFILES, observe, bilateral
        from libv90modem import MODES
        from libv90modem_caller import LibV90Caller
        from call_evidence import required_controls
        for mode, base in PROFILES.items():
            plan = build_software_plan(config(), args(modem="libv90modem",
                server="libv90modem", mode=mode, error_control="auto"))
            self.assertIn("library_pcm_verified", required_controls(plan))
            self.assertIn(mode, MODES)
            self.assertEqual(LibV90Caller(ROOT/"unused", ROOT, 15060, 90, 120, mode=mode).mode, mode)
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem="binmodem",server="libv90modem",mode=mode))
            if mode == "k56-60k":
                with self.assertRaises(ValueError):
                    build_software_plan(config(), args(modem="libv90modem",
                        server="libv90modem",mode=mode,sip_law="alaw"))
            up = 31200 if base == "x2" else 28800
            down = 60000 if mode == "k56-60k" else 56000
            logs = []
            for originator in (True,False):
                tx,rx = (up,down) if originator else (down,up)
                carrier = "x2" if base == "x2" else "K56flex"
                log = f"CONNECT {tx}/{rx} {carrier}\nMODEMLAB_G711_LAW ulaw\nMODEMLAB_PCM_PROFILE {mode} tx={tx} rx={rx}\n"
                if base == "x2":
                    log += "MODEMLAB_X2_FINAL law=0 marker=77 asked=15 up=31200\nMODEMLAB_X2_RECORD f37c 7fff\n"
                else:
                    log += f"MODEMLAB_K56_FINAL law=0 agreed=1 chosen=2\nMODEMLAB_K56_TRAIN offered=2 profile={int(mode=='k56-real')} trn1b=1 js=4\n"
                row = observe(mode,log,originator=originator,law="ulaw")
                self.assertTrue(row["verified"],(mode,row))
                self.assertFalse(observe(mode,log.replace(carrier,"V.34"),originator=originator,law="ulaw")["verified"])
                self.assertFalse(observe(mode,log.replace("MODEMLAB_PCM_PROFILE","missing"),originator=originator,law="ulaw")["verified"])
                logs.append(row)
            self.assertTrue(bilateral(*logs))
            self.assertFalse(bilateral(logs[0],dict(logs[1],rx=1)))

    def test_library_g711_law(self):
        from libv90modem import make_sdp, read_sdp, pack_rtp, unpack_rtp, silence_for
        import sip_audio
        for law, pt, value in (("ulaw",0,255),("alaw",8,213)):
            other = "alaw" if law == "ulaw" else "ulaw"
            for mode in ("v34","v90","v92","x2","k56"):
                plan = build_software_plan(config(), args(modem="libv90modem",
                    server="libv90modem",mode=mode,sip_law=law))
                self.assertEqual(plan["sip_audio"], {"law":law})
            sdp = make_sdp("127.0.0.1", 40000, law)
            self.assertEqual(read_sdp(sdp,"127.0.0.1",law),("127.0.0.1",40000))
            with self.assertRaises(ValueError):
                read_sdp(sdp,"127.0.0.1",other)
            with self.assertRaises(ValueError):
                read_sdp(sdp.replace(sip_audio.LAWS[law],sip_audio.LAWS[other]),"127.0.0.1",law)
            payload = bytes(range(160))
            packet = pack_rtp(payload,1,160,3,law)
            self.assertEqual(packet[1],pt)
            self.assertEqual(unpack_rtp(packet,law),(1,160,3,payload))
            self.assertIsNone(unpack_rtp(packet,other))
            self.assertEqual(silence_for(law),bytes([value])*160)
            state = {"negotiated_law":law,"rtp_received":1,"rtp_sent":1}
            log = f"MODEMLAB_G711_LAW {law}\n"
            self.assertTrue(sip_audio.verified({"law":law},sip_audio.observe_library(log,state,"v34")))
            self.assertFalse(sip_audio.observe_library(log,state,"x2")["native_verified"])
            self.assertFalse(sip_audio.observe_library(log,dict(state,rtp_received=0),"v34")["native_verified"])
            x2 = log+f"CONNECT 28800/32000 x2\nMODEMLAB_X2_FINAL law={int(law=='alaw')} marker=77 asked=1 up=28800\n"
            self.assertTrue(sip_audio.observe_library(x2,state,"x2")["native_verified"])
            k56 = log+f"CONNECT 28800/56000 K56flex\nMODEMLAB_K56_FINAL law={int(law=='alaw')} agreed=1 chosen=2\n"
            self.assertTrue(sip_audio.observe_library(k56,state,"k56")["native_verified"])
            self.assertFalse(sip_audio.observe_library(k56.replace("agreed=1","agreed=0"),state,"k56")["native_verified"])
        with self.assertRaises(ValueError):
            build_software_plan(config(),args(modem="libv90modem",server="libv90modem",sip_ptime=10))

    def test_native_g711_and_ptime(self):
        import sip_audio
        for law in ("alaw", "ulaw"):
            for pair in (("binmodem", "binmodem"), ("binmodem", "dmodem"),
                         ("dmodem", "binmodem")):
                plan = build_software_plan(config(), args(
                    modem=pair[0], server=pair[1], mode="v34", sip_law=law))
                self.assertEqual(plan["sip_audio"], {"law": law})
        for ptime in (10, 20, 30, 40):
            plan = build_software_plan(config(), args(
                modem="binmodem", server="binmodem", mode="v34",
                sip_law="alaw", sip_ptime=ptime))
            self.assertEqual(plan["sip_audio"], {"law": "alaw", "ptime_ms": ptime})
            self.assertIn(f"ptime_ms = {ptime}", sip_audio.account_lines(plan["sip_audio"]))
        self.assertIn("laws = a", sip_audio.account_lines({"law": "alaw"}))
        self.assertIn("laws = mu", sip_audio.account_lines({}))
        for pair, opts in (
                (("dmodem", "dmodem"), {"sip_law": "alaw"}),
                (("binmodem", "libv90modem"), {"sip_law": "ulaw"}),
                (("binmodem", "dmodem"), {"sip_ptime": 10}),
                (("binmodem", "binmodem"), {"sip_ptime": 5})):
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(
                    modem=pair[0], server=pair[1], mode="v34", **opts))
        native = sip_audio.observe_binmodem("[ 1.0] sip: answered; PCMA with 127.0.0.1:1234, 10 ms packets")
        self.assertTrue(sip_audio.verified({"law": "alaw", "ptime_ms": 10}, native))
        self.assertFalse(sip_audio.verified({"law": "ulaw"}, native))
        self.assertFalse(sip_audio.verified({"ptime_ms": 20}, native))
        self.assertFalse(sip_audio.verified({"law": "alaw"}, {}))
        peer = sip_audio.observe_dmodem("call 1: media up, PCMA, to 127.0.0.1:1234")
        self.assertTrue(sip_audio.verified({"law": "alaw"}, peer))
        self.assertFalse(sip_audio.verified({"ptime_ms": 10}, peer))

    def test_stage1b_media_and_auto_rate(self):
        from isdn_profiles import AUTO_RATE_MODES, configure_isdn
        from srtp_policy import observe_l16

        for mode in AUTO_RATE_MODES:
            plan = build_software_plan(config(), args(
                modem="dmodem", server="dmodem", mode=mode,
                error_control="raw", isdn_auto_rate=True))
            self.assertTrue(plan["isdn_auto_rate"])
            def command(text):
                return {"+B2": ["+B2:7"], "+CBST": ["+CBST:0,0,0"]}.get(
                    text[2:-1], ["OK"])
            result = configure_isdn(mode, command, auto_rate=True)
            self.assertEqual(result["cbst"], [0, 0, 0])
            self.assertTrue(result["automatic_rate"])
        for mode in ("clear", "v110-300", "v110-14400", "v110-28800", "v110-56000"):
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(
                    modem="dmodem", server="dmodem", mode=mode,
                    error_control="lapm", isdn_auto_rate=True))
        plan = build_software_plan(config(), args(
            modem="dmodem", server="dmodem", mode="varc", sip_l16=True))
        self.assertEqual(plan["sip_media"], {"SIP_L16": "yes"})
        with self.assertRaises(ValueError):
            build_software_plan(config(), args(
                modem="dmodem", server="binmodem", mode="varc", sip_l16=True))
        self.assertTrue(observe_l16("call 1: media up (early media), L16, to peer")["verified"])
        self.assertFalse(observe_l16("call 1: media up, PCMA, to peer")["verified"])
        self.assertFalse(observe_l16("")["verified"])
        self.assertFalse(observe_l16("media up, L16\nmedia up, PCMU")["verified"])

    def test_isdn_profile_planning(self):
        from isdn_profiles import ISDN_PROFILES

        for mode, profile in ISDN_PROFILES.items():
            rate, _, _, _, link = profile

            policies = (
                ("auto",) if link else
                ("lapm",) if rate == 56000 else
                ("raw", "lapm")
            )

            for policy in ("auto", "raw", "lapm"):
                values = dict(
                    modem="dmodem",
                    server="dmodem",
                    mode=mode,
                    error_control=policy,
                )

                with self.subTest(mode=mode, policy=policy):
                    if policy in policies:
                        plan = build_software_plan(
                            config(), args(**values)
                        )
                        self.assertEqual(plan["client_mode"], mode)
                    else:
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), args(**values)
                            )

    def test_isdn_profile_configuration(self):
        from isdn_profiles import (
            ISDN_PROFILES, configure_isdn,
        )

        for mode, profile in ISDN_PROFILES.items():
            rate, speed, bearer, b2, link = profile
            commands = []

            def command(text):
                commands.append(text)
                if text == "AT+B2?":
                    return [f"+B2: {b2}"]
                if text == "AT+CBST?":
                    return [f"+CBST: {speed},{bearer},0"]
                return ["OK"]

            result = configure_isdn(mode, command)

            self.assertEqual(result["rate_bps"], rate)
            self.assertIn(f"AT+B2={b2}", commands)
            self.assertIn(
                f"AT+CBST={speed},{bearer},0", commands
            )
            self.assertEqual(
                r"AT\V1" in commands, link is not None
            )

        with self.assertRaises(RuntimeError):
            configure_isdn("clear", lambda text: ["OK"])

    def test_isdn_connect_verification(self):
        from isdn_profiles import (
            ISDN_PROFILES, verify_isdn_connect,
        )

        for mode, profile in ISDN_PROFILES.items():
            rate, _, _, _, link = profile
            connect = f"CONNECT {rate}"

            if link:
                connect += "/" + link

            verify_isdn_connect(mode, connect)

            with self.assertRaises(RuntimeError):
                verify_isdn_connect(mode, "CONNECT 33600")

            if link:
                with self.assertRaises(RuntimeError):
                    verify_isdn_connect(mode, f"CONNECT {rate}")

    def test_clear_explicit_policies(self):
        for policy in ("raw", "lapm"):
            with self.subTest(policy=policy):
                plan = build_software_plan(
                    config(),
                    args(
                        modem="dmodem",
                        server="dmodem",
                        mode="clear",
                        error_control=policy,
                    ),
                )

                self.assertEqual(
                    plan["transport"], "direct_sip"
                )
                self.assertEqual(
                    plan["client_mode"], "clear"
                )
                self.assertEqual(
                    plan["server_mode"], "clear"
                )
                self.assertEqual(
                    plan["error_control_policy"], policy
                )

    def test_clear_requires_explicit_policy(self):
        with self.assertRaises(ValueError):
            build_software_plan(
                config(),
                args(
                    modem="dmodem",
                    server="dmodem",
                    mode="clear",
                    error_control="auto",
                ),
            )

    def test_clear_requires_dmodem_self_pair(self):
        backends = (
            "dmodem", "v90modem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                if caller == answerer == "dmodem":
                    continue

                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    with self.assertRaises(ValueError):
                        build_software_plan(
                            config(),
                            args(
                                modem=caller,
                                server=answerer,
                                mode="clear",
                                error_control="raw",
                            ),
                        )

    def test_clear_adapter_commands(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        self.assertEqual(MODES["clear"], "CLEAR")
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["clear"],
            "AT+MS=CLEAR",
        )

    def test_clear_waits_for_answerer(self):
        self.assertTrue(
            requires_answerer_data_ready(
                "dmodem", "dmodem", "clear"
            )
        )

    def test_dmodem_v91_self_pair(self):
        plan = build_software_plan(
            config(),
            args(
                modem="dmodem",
                server="dmodem",
                mode="v91",
            ),
        )

        self.assertEqual(plan["kind"], "software")
        self.assertEqual(plan["transport"], "direct_sip")
        self.assertEqual(plan["modem"], "dmodem")
        self.assertEqual(plan["server_name"], "dmodem")
        self.assertEqual(plan["client_mode"], "v91")
        self.assertEqual(plan["server_mode"], "v91")
        self.assertEqual(plan["error_control_policy"], "auto")

    def test_v91_requires_two_dmodem_endpoints(self):
        backends = (
            "dmodem", "v90modem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                if caller == answerer and caller in ("dmodem", "v90modem", "binmodem"):
                    continue

                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    with self.assertRaises(ValueError):
                        build_software_plan(
                            config(),
                            args(
                                modem=caller,
                                server=answerer,
                                mode="v91",
                            ),
                        )

    def test_binmodem_asymmetric_v23(self):
        from bin_v23 import PROFILES, observe
        from binmodem import MODES
        from binmodem_caller import BinModemCaller
        from call_evidence import required_controls
        for mode, rates in PROFILES.items():
            plan = build_software_plan(config(), args(modem="binmodem",
                server="binmodem", mode=mode, error_control="auto", size=128))
            self.assertIn("binmodem_v23_verified", required_controls(plan))
            caller = BinModemCaller(ROOT/"unused", ROOT, 15060, 90, 120, mode=mode)
            if "reverse" in mode:
                fast = rates[1]
                self.assertEqual(caller.native_mode, f"V23C,0,0,{fast},0,75")
                self.assertEqual(MODES[mode], f"V23C,0,0,{fast},0,{fast}")
            else:
                self.assertEqual(caller.native_mode, "V23C,0,0,600")
                self.assertEqual(MODES[mode], caller.native_mode)
            left = f"CONNECT {rates[0]}/{rates[1]} V.23"
            right = f"CONNECT {rates[1]}/{rates[0]} V.23"
            self.assertTrue(observe(mode,left,right))
            self.assertFalse(observe(mode,right,left))
            self.assertFalse(observe(mode,left,left))
            self.assertFalse(observe(mode,left,right.replace("V.23","V.21")))

    def test_frozen_digital_bearers(self):
        import v90_bearer as bearer
        import v120_xid
        self.assertTrue(v120_xid.selftest())
        from v90modem import native_mode, MODES
        from v90modem_caller import V90ModemCaller, caller_environment
        from binmodem_caller import BinModemCaller
        from call_evidence import required_controls
        for mode, (native, rate, sync, ack) in bearer.PROFILES.items():
            with self.subTest(mode=mode):
                plan = build_software_plan(config(), args(modem="v90modem",
                    server="v90modem", mode=mode, error_control="auto", size=128))
                self.assertIn("v90_bearer_verified", required_controls(plan))
                self.assertIn(mode, MODES)
                self.assertEqual(native_mode(mode), native)
                self.assertEqual(V90ModemCaller(ROOT/"unused", ROOT, 15060, 90, 15061, mode=mode).mode, mode)
                env = caller_environment(mode)
                self.assertEqual(env["ME_CLEARMODE"], "1")
                self.assertEqual(env.get("ME_V110_SYNC") == "1", sync)
                self.assertEqual(env.get("ME_V120_ACK") == "1", ack)
                self.assertEqual(env.get("ME_V120_VERIFY") == "1", mode in v120_xid.MODES)
                self.assertEqual("v120_xid_verified" in required_controls(plan), mode in v120_xid.MODES)
                commands = []
                bounded = native == "v110" or rate == 56000
                readback = f"+MS: {native.upper()},0,0,{rate},0,{rate}" if bounded else f"+MS: {native.upper()},1,0,0,0,0"
                def command(text):
                    commands.append(text)
                    return [readback, "OK"] if text == "AT+MS?" else ["OK"]
                bearer.configure(mode, command)
                with self.assertRaises(RuntimeError):
                    bearer.configure(mode, lambda text: ["OK"])
                self.assertTrue(commands[0].startswith("AT+MS="))
                self.assertEqual(env.get("ME_V120_COMPRESS") == "1", mode in bearer.COMPRESSED)
                restriction = "restricted, bit 8 = 1" if rate == 56000 else "unrestricted"
                diagnostics = ["V.42bis over V.120 P0 3 P1 1024 P2 32, sent 128 -> 128 octets"] if mode in bearer.COMPRESSED else []
                prefix = "Codec: CLEARMODE (RFC 4040, octets passed unmodified)\n"
                if native == "v110":
                    log = f"V.110: {rate} bit/s {'synchronous' if sync else 'async'} on a 9600 bit/s RA0 stream, 16 kbit/s intermediate rate, no V.8; searching for framing\nV.110: far end's S = X = ON; 107/109 ON, CONNECT {rate}"
                elif native == "v120":
                    log = ("V.120 Q.922 acknowledged mode" if ack else "V.120 UI frames") + f": {rate} bit/s on the DS0 ({restriction}), no V.8"
                    if ack:
                        log += "\nV.120 acknowledged mode: link up, 0 UI fallbacks, 0 resets, 0 go-back-N rewinds"
                else:
                    log = f"clear channel: {rate} bit/s on the DS0 ({restriction}), no V.8"
                self.assertTrue(bearer.observe(mode, f"CONNECT {rate}", prefix+log, diagnostics)["verified"])
                if mode in bearer.COMPRESSED:
                    self.assertFalse(bearer.observe(mode, f"CONNECT {rate}", prefix+log)["verified"])
                    self.assertFalse(bearer.observe(mode, f"CONNECT {rate}", prefix+log, [diagnostics[0].replace("P0 3","P0 0")])["verified"])
                self.assertFalse(bearer.observe(mode, f"CONNECT {rate}", log)["verified"])
                self.assertFalse(bearer.observe(mode, "CONNECT 1", prefix+log)["verified"])
                if ack:
                    self.assertFalse(bearer.observe(mode, f"CONNECT {rate}", prefix+log.replace("0 UI fallbacks","1 UI fallbacks"), diagnostics)["verified"])
        plan = build_software_plan(config(), args(modem="binmodem", server="binmodem", mode="v91"))
        self.assertIn("binmodem_v91_verified", required_controls(plan))
        self.assertEqual(BinModemCaller(ROOT/"unused", ROOT, 15060, 90, 120, mode="v91").native_mode, "V91")
        self.assertTrue(bearer.is_v91("CONNECT 62666/62666 V.91"))
        self.assertFalse(bearer.is_v91("CONNECT 33600/33600 V.34"))

    def test_dmodem_analogue_pcm_software_matrix(self):
        for answerer in (
            "dmodem", "v90modem",
            "libv90modem", "binmodem",
        ):
            for mode in ("v90", "v92"):
                with self.subTest(
                    answerer=answerer,
                    mode=mode,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem="dmodem",
                            server=answerer,
                            mode=mode,
                        ),
                    )

                    self.assertEqual(plan["modem"], "dmodem")
                    self.assertEqual(plan["server_name"], answerer)
                    self.assertEqual(plan["client_mode"], mode)
                    self.assertEqual(plan["server_mode"], mode)
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    self.assertEqual(
                        native_software_ec_policy("dmodem", mode),
                        "auto",
                    )

    def test_dmodem_pcm_role_readback(self):
        from dmodem_caller import DModemCaller

        for mode, selection in (
            ("v90", "AT+MS=90"),
            ("v92", "AT+MS=92"),
        ):
            with self.subTest(mode=mode):
                native = DModemCaller(
                    ROOT / "unused",
                    ROOT, 15060, 90,
                    mode=mode,
                )

                def at_ok(*args, **kwargs):
                    if args[1] == "ATS117?":
                        kwargs["lines"].extend(["002", "OK"])

                with patch(
                    "dmodem_caller.at",
                    side_effect=at_ok,
                ) as command:
                    native.initialize()

                self.assertEqual(
                    [c.args[1] for c in command.call_args_list],
                    [
                        "AT", "ATE0Q0V1", "ATX3",
                        selection, "AT+MS?",
                        "ATS0=0", "ATS7=90", "AT+MR=1", "AT+ER=1", "AT+DR=1",
                        "ATS117=2", "ATS117?",
                    ],
                )

                def at_bad(*args, **kwargs):
                    if args[1] == "ATS117?":
                        kwargs["lines"].extend(["001", "OK"])

                with patch(
                    "dmodem_caller.at",
                    side_effect=at_bad,
                ):
                    with self.assertRaises(RuntimeError):
                        native.initialize()

    def test_dmodem_native_mode_commands(self):
        from dmodem_caller import DModemCaller
        from dmodem import MODES

        self.assertEqual(MODES["v21"], "V21")
        self.assertEqual(MODES["b103"], "B103,0")
        self.assertEqual(MODES["b212"], "B212,0")
        self.assertEqual(MODES["v23c"], "V23C,0")
        self.assertEqual(MODES["v22bis"], "V22B")
        self.assertEqual(
            MODES["v22-1200"], "V22,0,1200,1200",
        )
        self.assertEqual(MODES["v32"], "32")
        self.assertEqual(MODES["v91"], "91")
        self.assertEqual(MODES["v32terbo"], "232")

        for mode, expected in (
            ("v21", "AT+MS=V21,0"),
            ("b103", "AT+MS=B103,0"),
            ("b212", "AT+MS=B212,0"),
            ("v23c", "AT+MS=V23C,0"),
            ("v22bis", "AT+MS=V22B,0"),
            ("v22-1200", "AT+MS=V22,0,1200,1200"),
            ("v32", "AT+MS=32,0"),
            ("v32bis", "AT+MS=132,0"),
            ("v32terbo", "AT+MS=232"),
            ("zyx", "AT+MS=ZYX"),
            ("vcvm", "AT+MS=VCVM"),
            ("v61", "AT+MS=V61"),
            ("hst", "AT+MS=HST"),
            ("v26ter", "AT+MS=V26T"),
            ("v26bis", "AT+MS=V26B"),
            ("vfc", "AT+MS=VFC,0"),
            ("pep", "AT+MS=PEP,0"),
            ("v29-fastpos", "AT+MS=V29FP,0,4800,9600"),
            ("v34", "AT+MS=34,0"),
            ("k56", "AT+MS=56"),
            ("x2", "AT+MS=X2"),
            ("v91", "AT+MS=91"),
        ):
            with self.subTest(mode=mode):
                caller = DModemCaller(
                    ROOT / "unused",
                    ROOT,
                    15060,
                    90,
                    mode=mode,
                )

                with patch("dmodem_caller.at") as native:
                    caller.initialize()

                commands = [
                    call.args[1]
                    for call in native.call_args_list
                ]

                self.assertEqual(
                    commands,
                    [
                        "AT",
                        "ATE0Q0V1",
                        "ATX3",
                        expected,
                        "AT+MS?",
                        "ATS0=0",
                        "ATS7=90", "AT+MR=1", "AT+ER=1", "AT+DR=1",
                    ],
                )

        for mode in ("unsupported",):
            with self.assertRaises(ValueError):
                DModemCaller(
                    ROOT / "unused",
                    ROOT,
                    15060,
                    90,
                    mode=mode,
                )

    def test_library_legacy_profiles(self):
        from library_legacy import RATE_MODES, observe, verify
        from libv90modem import MODES
        from libv90modem_caller import LibV90Caller
        for mode in RATE_MODES:
            rate = int(mode.split("-")[1])
            self.assertIn(mode, MODES)
            self.assertEqual(LibV90Caller(ROOT / "unused", ROOT, 15060, 90, 120, mode=mode).mode, mode)
            plan = build_software_plan(config(), args(modem="libv90modem", server="libv90modem", mode=mode))
            banner = f"{rate}/{rate} V.32bis"
            self.assertTrue(verify(plan, banner, banner))
            self.assertFalse(verify(plan, banner, "9600/4800 V.32bis"))
            self.assertFalse(verify(plan, banner, ""))
            with self.assertRaises(ValueError):
                build_software_plan(config(), args(modem="binmodem", server="libv90modem", mode=mode))
        self.assertTrue(observe("v22-1200", "1200/1200 V.22"))
        self.assertFalse(observe("v22-1200", "1200/1200 V.22bis"))
        self.assertFalse(observe("v22-1200", "2400/2400 V.22"))
        self.assertTrue(observe("v32", "9600/9600 V.32"))
        self.assertFalse(observe("v32", "9600/9600 V.32bis"))

    def test_v32bis_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v32bis",
                    )

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["client_mode"], "v32bis",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v32bis",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v32terbo_software_matrix(self):
        supported = {"dmodem", "binmodem", "libv90modem"}

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v32terbo",
                    )

                    if not {caller, answerer} <= supported:
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["transport"], "direct_sip",
                    )
                    self.assertEqual(
                        plan["client_mode"], "v32terbo",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v32terbo",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v32_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v32",
                    )

                    if caller == answerer == "libv90modem":
                        with self.assertRaises(ValueError):
                            build_software_plan(config(), options)
                        continue

                    plan = build_software_plan(config(), options)

                    self.assertEqual(plan["kind"], "software")
                    self.assertEqual(plan["transport"], "direct_sip")
                    self.assertEqual(plan["client_mode"], "v32")
                    self.assertEqual(plan["server_mode"], "v32")
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v22bis_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem=caller,
                            server=answerer,
                            mode="v22bis",
                        ),
                    )

                    self.assertEqual(plan["kind"], "software")
                    self.assertEqual(plan["client_mode"], "v22bis")
                    self.assertEqual(plan["server_mode"], "v22bis")
                    self.assertEqual(
                        plan["error_control_policy"], "auto"
                    )

    def test_v22bis_native_modes(self):
        from v90modem import native_mode, MODES
        from v90modem_caller import V90ModemCaller
        from libv90modem_caller import LibV90Caller

        self.assertIn("v22bis", MODES)
        self.assertIn("v22", MODES)
        self.assertEqual(native_mode("v22bis"), "v22")
        self.assertEqual(native_mode("v22"), "v22")
        self.assertEqual(native_mode("v22-1200"), "v22-1200")
        self.assertEqual(native_mode("v90"), "v90")

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="v22bis",
        )

        self.assertEqual(caller.mode, "v22bis")

        caller = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v22bis",
        )

        self.assertEqual(caller.mode, "v22bis")

    def test_v21_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem=caller,
                            server=answerer,
                            mode="v21",
                        ),
                    )

                    self.assertEqual(plan["kind"], "software")
                    self.assertEqual(plan["transport"], "direct_sip")
                    self.assertEqual(plan["client_mode"], "v21")
                    self.assertEqual(plan["server_mode"], "v21")
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v21_native_modes(self):
        from v90modem import native_mode, MODES
        from v90modem_caller import V90ModemCaller
        from libv90modem_caller import LibV90Caller
        from binmodem_caller import BinModemCaller

        self.assertIn("v21", MODES)
        self.assertEqual(native_mode("v21"), "v21")

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="v21",
        )
        self.assertEqual(caller.mode, "v21")

        caller = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v21",
        )
        self.assertEqual(caller.mode, "v21")

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v21",
        )
        self.assertEqual(caller.native_mode, "V21")

    def test_v22_1200_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v22-1200",
                    )

                    if caller == answerer == "libv90modem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "v22-1200",
                    )

                    self.assertEqual(
                        plan["server_mode"], "v22-1200",
                    )

                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v22_1200_native_modes(self):
        from v90modem import native_mode, MODES
        from v90modem_caller import V90ModemCaller
        from binmodem_caller import BinModemCaller

        self.assertIn("v22-1200", MODES)

        self.assertEqual(
            native_mode("v22-1200"), "v22-1200",
        )

        self.assertEqual(native_mode("v22bis"), "v22")
        self.assertEqual(native_mode("v22"), "v22")

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="v22-1200",
        )

        self.assertEqual(caller.mode, "v22-1200")

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v22-1200",
        )

        self.assertEqual(
            caller.native_mode,
            "V22B,0,1200,1200",
        )

        self.assertTrue(
            requires_answerer_data_ready(
                "v90modem", "binmodem", "v22-1200",
            )
        )

        self.assertFalse(
            requires_answerer_data_ready(
                "binmodem", "v90modem", "v22-1200",
            )
        )

        self.assertEqual(
            native_software_ec_policy(
                "v90modem", "v22-1200",
            ),
            "auto",
        )

    def test_v22_raw_profile_scope(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        expected = {
            ("v90modem", "v90modem"),
            ("v90modem", "binmodem"),
            ("dmodem", "v90modem"),
            ("dmodem", "binmodem"),
        }

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    self.assertEqual(
                        v22_raw_profile(
                            caller, answerer,
                            "v22-1200",
                        ),
                        (caller, answerer) in expected,
                    )

                    self.assertEqual(
                        requires_answerer_data_ready(
                            caller, answerer, "v22-1200",
                        ),
                        (caller, answerer) in expected,
                    )

                    for mode in (
                        "v21", "v22bis", "v32bis",
                        "v34", "v90", "v92",
                    ):
                        self.assertFalse(
                            v22_raw_profile(
                                caller, answerer,
                                mode,
                            )
                        )

    def test_b103_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem=caller,
                            server=answerer,
                            mode="b103",
                        ),
                    )

                    self.assertEqual(
                        plan["client_mode"], "b103",
                    )

                    self.assertEqual(
                        plan["server_mode"], "b103",
                    )

                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    self.assertTrue(
                        requires_answerer_data_ready(
                            caller, answerer, "b103",
                        )
                    )

                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "b103",
                        )
                    )

    def test_b103_native_modes(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from libv90modem_caller import LibV90Caller
        from binmodem_caller import BinModemCaller
        from dmodem_caller import DModemCaller

        self.assertEqual(native_mode("b103"), "b103")

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="b103",
        )
        self.assertEqual(caller.mode, "b103")

        caller = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="b103",
        )
        self.assertEqual(caller.mode, "b103")

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="b103",
        )
        self.assertEqual(caller.native_mode, "B103")

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["b103"],
            "AT+MS=B103,0",
        )

        for backend in (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        ):
            self.assertEqual(
                native_software_ec_policy(
                    backend, "b103",
                ),
                "raw" if backend == "v90modem" else "auto",
            )

    def test_b212_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    plan = build_software_plan(
                        config(),
                        args(
                            modem=caller,
                            server=answerer,
                            mode="b212",
                        ),
                    )

                    self.assertEqual(
                        plan["client_mode"], "b212",
                    )

                    self.assertEqual(
                        plan["server_mode"], "b212",
                    )

                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    self.assertEqual(
                        requires_answerer_data_ready(
                            caller, answerer, "b212",
                        ),
                        b212_raw_profile(
                            caller, answerer, "b212",
                        ),
                    )

                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "b212",
                        ),
                        "auto",
                    )

                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "b212",
                        )
                    )

    def test_b212_native_modes(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from libv90modem_caller import LibV90Caller
        from binmodem_caller import BinModemCaller
        from dmodem_caller import DModemCaller

        self.assertEqual(native_mode("b212"), "b212")

        v90 = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="b212",
        )

        lib = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="b212",
        )

        native = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="b212",
        )

        self.assertEqual(v90.mode, "b212")
        self.assertEqual(lib.mode, "b212")
        self.assertEqual(native.native_mode, "B212")

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["b212"],
            "AT+MS=B212,0",
        )

    def test_b212_raw_profile_scope(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        expected = {
            ("v90modem", "v90modem"),
            ("dmodem", "v90modem"),
            ("dmodem", "binmodem"),
            ("libv90modem", "v90modem"),
            ("binmodem", "v90modem"),
        }

        for caller in backends:
            for answerer in backends:
                self.assertEqual(
                    b212_raw_profile(
                        caller, answerer, "b212",
                    ),
                    (caller, answerer) in expected,
                )

                self.assertEqual(
                    requires_answerer_data_ready(
                        caller, answerer, "b212",
                    ),
                    (caller, answerer) in expected,
                )

                for mode in (
                    "v21", "b103", "v22-1200",
                    "v22bis", "v32bis", "v34",
                    "v90", "v92",
                ):
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, mode,
                        )
                    )

    def test_b212_raw_native_callers(self):
        from libv90modem_caller import LibV90Caller
        from binmodem_caller import BinModemCaller

        for cls in (LibV90Caller, BinModemCaller):
            caller = cls(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode="b212",
            )

            self.assertEqual(caller.ec_policy, "auto")

            fields = caller.configure_native_raw()

            self.assertEqual(caller.ec_policy, "raw")
            self.assertEqual(
                fields["error_control_requested"], "raw",
            )

            self.assertFalse(
                fields["error_control_applied"]
            )

            other = cls(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode="v34",
            )

            with self.assertRaises(ValueError):
                other.configure_native_raw()

            self.assertEqual(other.ec_policy, "auto")

    def test_v23c_software_matrix(self):
        supported = {
            "v90modem", "dmodem", "binmodem",
        }

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v23c",
                    )

                    if not ({caller, answerer} <= supported or caller == answerer == "libv90modem"):
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "v23c",
                    )

                    self.assertEqual(
                        plan["server_mode"], "v23c",
                    )

                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    self.assertTrue(
                        requires_answerer_data_ready(
                            caller, answerer, "v23c",
                        )
                    )

                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "v23c",
                        )
                    )

                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "v23c",
                        )
                    )

    def test_v23c_native_modes(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem_caller import DModemCaller

        self.assertEqual(
            native_mode("v23c"), "v23c",
        )

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="v23c",
        )

        self.assertEqual(caller.mode, "v23c")

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v23c",
        )

        self.assertEqual(
            caller.native_mode, "V23C",
        )

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["v23c"],
            "AT+MS=V23C,0",
        )

        for backend in (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        ):
            self.assertEqual(
                native_software_ec_policy(
                    backend, "v23c",
                ),
                "raw" if backend == "v90modem"
                else "auto",
            )

    def test_x2_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="x2",
                    )

                    if caller == "libv90modem" and answerer != "libv90modem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "x2",
                    )
                    self.assertEqual(
                        plan["server_mode"], "x2",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    for backend in (caller, answerer):
                        self.assertEqual(
                            native_software_ec_policy(
                                backend, "x2",
                            ),
                            "auto",
                        )

                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "x2",
                        )
                    )

                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "x2",
                        )
                    )

                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "x2",
                        )
                    )

    def test_x2_native_callers(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem_caller import DModemCaller
        from libv90modem_caller import LibV90Caller

        self.assertEqual(native_mode("x2"), "x2")

        v90 = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="x2",
        )

        native = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="x2",
        )

        self.assertEqual(v90.mode, "x2")
        self.assertEqual(native.native_mode, "X2")

        dmodem = DModemCaller(
            ROOT / "unused", ROOT,
            15060, 90,
            mode="x2",
        )
        self.assertEqual(dmodem.mode, "x2")

        library = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="x2",
        )
        self.assertEqual(library.mode, "x2")

        self.assertNotIn(
            "ME_V92_PCM_UPSTREAM",
            caller_environment("x2"),
        )

    def test_k56_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="k56",
                    )

                    if caller == "libv90modem" and answerer != "libv90modem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "k56",
                    )
                    self.assertEqual(
                        plan["server_mode"], "k56",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

                    for backend in (caller, answerer):
                        self.assertEqual(
                            native_software_ec_policy(
                                backend, "k56",
                            ),
                            "auto",
                        )

                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "k56",
                        )
                    )

                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "k56",
                        )
                    )

                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "k56",
                        )
                    )

    def test_k56_native_callers(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem_caller import DModemCaller
        from libv90modem_caller import LibV90Caller

        self.assertEqual(native_mode("k56"), "k56")

        v90 = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="k56",
        )

        native = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="k56",
        )

        self.assertEqual(v90.mode, "k56")
        self.assertEqual(native.native_mode, "K56")

        dmodem = DModemCaller(
            ROOT / "unused", ROOT,
            15060, 90,
            mode="k56",
        )
        self.assertEqual(dmodem.mode, "k56")

        library = LibV90Caller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="k56",
        )
        self.assertEqual(library.mode, "k56")

        self.assertNotIn(
            "ME_V92_PCM_UPSTREAM",
            caller_environment("k56"),
        )

    def test_x2_symmetric_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller, answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="x2-symm",
                    )

                    if caller != answerer or caller not in ("v90modem", "dmodem"):
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "x2-symm",
                    )
                    self.assertEqual(
                        plan["server_mode"], "x2-symm",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "x2-symm",
                        ),
                        "auto",
                    )
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "x2-symm",
                        )
                    )

    def test_x2_symmetric_native_caller(self):
        from v90modem import native_mode
        from v90modem_caller import V90ModemCaller
        from binmodem_caller import BinModemCaller

        self.assertEqual(
            native_mode("x2-symm"), "x2-symm",
        )

        caller = V90ModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 15061,
            mode="x2-symm",
        )

        self.assertEqual(caller.mode, "x2-symm")

        with patch.dict(os.environ, {
            "ME_MODE": "v92",
            "ME_V90_ROLE": "analogue",
            "ME_V92_PCM_UPSTREAM": "1",
            "ME_X2_CONTROL_LAW": "alaw",
        }):
            env = caller_environment("x2-symm")

            for key in (
                "ME_MODE",
                "ME_V90_ROLE",
                "ME_V92_PCM_UPSTREAM",
                "ME_X2_CONTROL_LAW",
            ):
                self.assertNotIn(key, env)

        with self.assertRaises(ValueError):
            BinModemCaller(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode="x2-symm",
            )

    def test_hst_software_matrix(self):
        originators = {"dmodem", "binmodem"}
        answerers = {"dmodem", "binmodem", "libv90modem"}

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="hst",
                    )

                    if caller not in originators or answerer not in answerers:
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["transport"], "direct_sip",
                    )
                    self.assertEqual(
                        plan["client_mode"], "hst",
                    )
                    self.assertEqual(
                        plan["server_mode"], "hst",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_hst_native_callers(self):
        from dmodem_caller import DModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem import MODES

        self.assertEqual(MODES["hst"], "HST")

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["hst"],
            "AT+MS=HST",
        )

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="hst",
        )

        self.assertEqual(caller.native_mode, "HST")

        for a in ("dmodem", "binmodem"):
            self.assertEqual(
                native_software_ec_policy(a, "hst"),
                "auto",
            )

            for b in ("dmodem", "binmodem"):
                self.assertFalse(
                    requires_answerer_data_ready(
                        a, b, "hst",
                    )
                )

                self.assertFalse(
                    v22_raw_profile(a, b, "hst")
                )

                self.assertFalse(
                    b212_raw_profile(a, b, "hst")
                )

    def test_libv90modem_hst_answer_policy(self):
        from libv90modem import MODES
        from error_control import validate_server_policy
        from libv90modem_caller import LibV90Caller

        self.assertIn("hst", MODES)

        self.assertEqual(
            validate_server_policy(
                "libv90modem", "auto", "hst",
            ),
            "auto",
        )

        for policy in ("raw", "lapm"):
            with self.assertRaises(ValueError):
                validate_server_policy(
                    "libv90modem", policy, "hst",
                )

        self.assertEqual(
            validate_server_policy(
                "libv90modem", "lapm", "v90",
            ),
            "lapm",
        )

        with self.assertRaises(ValueError):
            LibV90Caller(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode="hst",
            )

    def test_hst_xid_profile(self):
        from libv90modem import MODES
        from libv90modem_caller import LibV90Caller
        from error_control import validate_server_policy
        from hst_xid import observe_xid
        self.assertIn("hst-xid", MODES)
        self.assertEqual(LibV90Caller(ROOT/"unused",ROOT,15060,90,120,mode="hst-xid").mode,"hst-xid")
        self.assertEqual(validate_server_policy("libv90modem","auto","hst-xid"),"auto")
        for policy in ("raw","lapm"):
            with self.assertRaises(ValueError):
                validate_server_policy("libv90modem",policy,"hst-xid")
        log = "\n".join(("MODEMLAB_HST_ENDPOINT_LINKED 1",
            "MODEMLAB_HST_XID_BOOTSTRAP 2400/2400","DATA MOVING","DATA STOPPED",
            "RATES 450/9600","DATA MOVING","MODEMLAB_HST_XID_READY tx=450 rx=9600 trigger=1",
            "MODEMLAB_EC_PROTOCOL mnp","CONNECT 450/9600 HST"))
        self.assertTrue(observe_xid(log)["verified"])
        self.assertFalse(observe_xid(log.replace("DATA STOPPED","ignored"))["verified"])
        self.assertFalse(observe_xid(log.replace("CONNECT 450/9600 HST","CONNECT 2400/2400 V.22bis"))["verified"])
        self.assertFalse(observe_xid(log.replace("trigger=1","trigger=0"))["verified"])
        self.assertTrue(requires_answerer_data_ready("libv90modem","libv90modem","hst-xid"))

    def test_v23_half_duplex(self):
        from v23_half import observe_half
        for mode,rate in (("v23-half",1200),("v23-half-600",600)):
            plan=build_software_plan(config(),args(modem="libv90modem",server="libv90modem",mode=mode,size=128))
            self.assertEqual(plan["size"],128)
            for extra in ({"size":257},{"size":128,"window":64},{"size":128,"rate":100}):
                options=dict(modem="libv90modem",server="libv90modem",mode=mode)
                options.update(extra)
                with self.assertRaises(ValueError):
                    build_software_plan(config(),args(**options))
            log="\n".join((f"CONNECT {rate}/{rate} V.23","MODEMLAB_EC_PROTOCOL raw",
                "MODEMLAB_V23_TURN 0","MODEMLAB_V23_RTS on rc=0 bytes=128",
                "MODEMLAB_V23_TURN 1","MODEMLAB_V23_RTS off rc=0 bytes=128",
                "MODEMLAB_V23_TURN 0","MODEMLAB_V23_TURN 2",
                f"MODEMLAB_V23_HALF_FINAL rate={rate} bytes=128 ok=1",
                "MODEMLAB_ASYNC_FRAME_ERRORS 0","STATS rx=128 tx=128"))
            self.assertTrue(observe_half(log,True,mode,128)["verified"])
            self.assertFalse(observe_half(log,False,mode,128)["verified"])
            self.assertFalse(observe_half(log.replace("MODEMLAB_V23_TURN 2","ignored"),True,mode,128)["verified"])

    def test_v26ter_software_matrix(self):
        supported = {"dmodem", "binmodem"}

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v26ter",
                    )

                    if not {caller, answerer} <= supported:
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["transport"], "direct_sip",
                    )
                    self.assertEqual(
                        plan["client_mode"], "v26ter",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v26ter",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v26ter_native_callers(self):
        from dmodem_caller import DModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem import MODES as DMODES
        from binmodem import MODES as BMODES

        self.assertEqual(DMODES["v26ter"], "V26T")
        self.assertEqual(BMODES["v26ter"], "V26T")

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["v26ter"],
            "AT+MS=V26T",
        )

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v26ter",
        )

        self.assertEqual(caller.native_mode, "V26T")

        for a in ("dmodem", "binmodem"):
            self.assertEqual(
                native_software_ec_policy(a, "v26ter"),
                "auto",
            )

            for b in ("dmodem", "binmodem"):
                self.assertFalse(
                    requires_answerer_data_ready(
                        a, b, "v26ter",
                    )
                )

                self.assertFalse(
                    v22_raw_profile(a, b, "v26ter")
                )

                self.assertFalse(
                    b212_raw_profile(a, b, "v26ter")
                )

    def test_v26bis_software_matrix(self):
        supported = {"dmodem", "binmodem"}

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v26bis",
                    )

                    if not {caller, answerer} <= supported:
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["kind"], "software",
                    )
                    self.assertEqual(
                        plan["transport"], "direct_sip",
                    )
                    self.assertEqual(
                        plan["client_mode"], "v26bis",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v26bis",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )

    def test_v26bis_native_callers(self):
        from dmodem_caller import DModemCaller
        from binmodem_caller import BinModemCaller
        from dmodem import MODES as DMODES
        from binmodem import MODES as BMODES

        self.assertEqual(DMODES["v26bis"], "V26B")
        self.assertEqual(BMODES["v26bis"], "V26B")

        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["v26bis"],
            "AT+MS=V26B",
        )

        caller = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="v26bis",
        )

        self.assertEqual(caller.native_mode, "V26B")

        for a in ("dmodem", "binmodem"):
            self.assertEqual(
                native_software_ec_policy(a, "v26bis"),
                "auto",
            )

            for b in ("dmodem", "binmodem"):
                self.assertTrue(
                    requires_answerer_data_ready(
                        a, b, "v26bis",
                    )
                )

                self.assertFalse(
                    v22_raw_profile(a, b, "v26bis")
                )

                self.assertFalse(
                    b212_raw_profile(a, b, "v26bis")
                )

    def test_half_duplex_fsk_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for mode in ("b202", "v23s"):
            for caller in backends:
                for answerer in backends:
                    with self.subTest(
                        mode=mode,
                        caller=caller,
                        answerer=answerer,
                    ):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                        )

                        if caller != "binmodem" or answerer != "binmodem":
                            with self.assertRaises(ValueError):
                                build_software_plan(
                                    config(), options,
                                )
                            continue

                        plan = build_software_plan(
                            config(), options,
                        )

                        self.assertEqual(
                            plan["client_mode"], mode,
                        )
                        self.assertEqual(
                            plan["server_mode"], mode,
                        )
                        self.assertEqual(
                            plan["error_control_policy"], "auto",
                        )
                        self.assertTrue(
                            requires_answerer_data_ready(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            v22_raw_profile(caller, answerer, mode)
                        )
                        self.assertFalse(
                            b212_raw_profile(caller, answerer, mode)
                        )

    def test_half_duplex_fsk_native_callers(self):
        from binmodem import MODES
        from binmodem_caller import BinModemCaller

        for mode, selection in (
            ("b202", "B202"),
            ("v23s", "V23S"),
        ):
            self.assertEqual(MODES[mode], selection)

            caller = BinModemCaller(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode=mode,
            )

            self.assertEqual(
                caller.native_mode, selection,
            )

            self.assertEqual(
                native_software_ec_policy("binmodem", mode),
                "auto",
            )

    def test_fourwire_software_matrix(self):
        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for mode in ("v26", "v26-altb", "v33"):
            for caller in backends:
                for answerer in backends:
                    with self.subTest(
                        mode=mode,
                        caller=caller,
                        answerer=answerer,
                    ):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                        )

                        if caller != "binmodem" or answerer != "binmodem":
                            with self.assertRaises(ValueError):
                                build_software_plan(
                                    config(), options,
                                )
                            continue

                        plan = build_software_plan(
                            config(), options,
                        )

                        self.assertEqual(
                            plan["client_mode"], mode,
                        )
                        self.assertEqual(
                            plan["server_mode"], mode,
                        )
                        self.assertEqual(
                            plan["error_control_policy"], "auto",
                        )
                        self.assertTrue(
                            requires_answerer_data_ready(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            v22_raw_profile(caller, answerer, mode)
                        )
                        self.assertFalse(
                            b212_raw_profile(caller, answerer, mode)
                        )

    def test_fourwire_native_callers(self):
        from binmodem import MODES
        from binmodem_caller import BinModemCaller

        for mode, selection in (
            ("v26", "V26"),
            ("v26-altb", "V26ALTB"),
            ("v33", "V33"),
        ):
            self.assertEqual(MODES[mode], selection)

            caller = BinModemCaller(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode=mode,
            )

            self.assertEqual(
                caller.native_mode, selection,
            )

            self.assertEqual(
                native_software_ec_policy("binmodem", mode),
                "auto",
            )

    def test_vfc_pep_software_matrix(self):
        from dmodem import MODES

        self.assertEqual(MODES["vfc"], "VFC,0")
        self.assertEqual(MODES["pep"], "PEP,0")

        backends = (
            "dmodem", "v90modem",
            "libv90modem", "binmodem",
        )

        for mode in ("vfc", "pep"):
            for caller in backends:
                for answerer in backends:
                    with self.subTest(
                        mode=mode,
                        caller=caller,
                        answerer=answerer,
                    ):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                        )

                        if not (caller == answerer == "dmodem" or
                                mode == "vfc" and {caller, answerer} <= {"dmodem", "libv90modem"}):
                            with self.assertRaises(ValueError):
                                build_software_plan(
                                    config(), options,
                                )
                            continue

                        plan = build_software_plan(
                            config(), options,
                        )

                        self.assertEqual(
                            plan["client_mode"], mode,
                        )
                        self.assertEqual(
                            plan["server_mode"], mode,
                        )
                        self.assertEqual(
                            plan["error_control_policy"], "auto",
                        )
                        self.assertEqual(
                            native_software_ec_policy(
                                caller, mode,
                            ),
                            "auto",
                        )
                        self.assertFalse(
                            requires_answerer_data_ready(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            v22_raw_profile(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            b212_raw_profile(
                                caller, answerer, mode,
                            )
                        )

    def test_hst96_software_matrix(self):
        from binmodem import MODES
        from binmodem_caller import BinModemCaller

        self.assertEqual(MODES["hst96"], "HST96")
        self.assertEqual(MODES["hst"], "HST")

        native = BinModemCaller(
            ROOT / "unused", ROOT,
            15060, 90, 120,
            mode="hst96",
        )

        self.assertEqual(
            native.native_mode, "HST96",
        )

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="hst96",
                    )

                    if caller != "binmodem" or answerer != "binmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "hst96",
                    )
                    self.assertEqual(
                        plan["server_mode"], "hst96",
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "hst96",
                        ),
                        "auto",
                    )
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "hst96",
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "hst96",
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "hst96",
                        )
                    )

    def test_varc_software_matrix(self):
        from binmodem import MODES
        from binmodem_caller import BinModemCaller

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        selections = {
            "varc": "VARC",
            "varc-qam": "VARCQ",
            "varc-pcm": "VARCP",
        }

        for mode, selection in selections.items():
            self.assertEqual(MODES[mode], selection)

            native = BinModemCaller(
                ROOT / "unused", ROOT,
                15060, 90, 120,
                mode=mode,
            )

            self.assertEqual(
                native.native_mode, selection,
            )

            for caller in backends:
                for answerer in backends:
                    with self.subTest(
                        mode=mode,
                        caller=caller,
                        answerer=answerer,
                    ):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                        )

                        if not {caller, answerer} <= {"dmodem", "binmodem"}:
                            with self.assertRaises(ValueError):
                                build_software_plan(
                                    config(), options,
                                )
                            continue

                        plan = build_software_plan(
                            config(), options,
                        )

                        self.assertEqual(
                            plan["client_mode"], mode,
                        )
                        self.assertEqual(
                            plan["server_mode"], mode,
                        )
                        self.assertEqual(
                            plan["error_control_policy"], "auto",
                        )
                        self.assertEqual(
                            native_software_ec_policy(
                                caller, mode,
                            ),
                            "auto",
                        )
                        self.assertTrue(
                            requires_answerer_data_ready(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            v22_raw_profile(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            b212_raw_profile(
                                caller, answerer, mode,
                            )
                        )

        # Legacy 2W aliases are deliberately not exposed.
        for mode in (
            "varc-2w",
            "varc-qam-2w",
            "varc-pcm-2w",
        ):
            with self.assertRaises(ValueError):
                build_software_plan(
                    config(),
                    args(
                        modem="binmodem",
                        server="binmodem",
                        mode=mode,
                    ),
                )

    def test_fastpos_software_matrix(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        mode = "v29-fastpos"

        self.assertEqual(
            MODES[mode], "V29FP,0,4800,9600",
        )
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS[mode],
            "AT+MS=V29FP,0,4800,9600",
        )

        backends = (
            "v90modem", "dmodem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode=mode,
                    )

                    if caller != "dmodem" or answerer != "dmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], mode,
                    )
                    self.assertEqual(
                        plan["server_mode"], mode,
                    )
                    self.assertEqual(
                        plan["error_control_policy"], "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, mode,
                        ),
                        "raw",
                    )
                    self.assertTrue(
                        requires_answerer_data_ready(
                            caller, answerer, mode,
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, mode,
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, mode,
                        )
                    )

        self.assertEqual(
            native_software_ec_policy("dmodem", "pep"),
            "auto",
        )
        self.assertEqual(
            native_software_ec_policy("dmodem", "vfc"),
            "auto",
        )

    def test_fastconnect_profiles(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        profiles = {
            "v22-fast": "V22,0,1200,1200",
            "v22bis-fast": "V22B,0",
            "b212-fast": "B212,0",
        }

        backends = (
            "dmodem", "binmodem",
            "v90modem", "libv90modem",
        )

        for mode, selection in profiles.items():
            self.assertEqual(MODES[mode], selection)
            self.assertEqual(
                DModemCaller.MODULATION_COMMANDS[mode],
                "AT+MS=" + selection,
            )

            native = DModemCaller(
                ROOT / "unused", ROOT, 15060, 90,
                mode=mode,
            )

            def at_ok(*args, **kwargs):
                if args[1] == "ATS49?":
                    kwargs["lines"].extend(["001", "OK"])

            with patch(
                "dmodem_caller.at",
                side_effect=at_ok,
            ) as command:
                native.initialize()

            commands = [
                call.args[1]
                for call in command.call_args_list
            ]

            self.assertEqual(
                commands,
                [
                    "AT", "ATE0Q0V1", "ATX3",
                    "AT+MS=" + selection,
                    "AT+MS?", "ATS0=0", "ATS7=90", "AT+MR=1", "AT+ER=1", "AT+DR=1",
                    "ATS49=1", "ATS49?",
                ],
            )

            def at_bad(*args, **kwargs):
                if args[1] == "ATS49?":
                    kwargs["lines"].extend(["000", "OK"])

            with patch(
                "dmodem_caller.at",
                side_effect=at_bad,
            ):
                with self.assertRaises(RuntimeError):
                    native.initialize()

            for caller in backends:
                for answerer in backends:
                    with self.subTest(
                        mode=mode,
                        caller=caller,
                        answerer=answerer,
                    ):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                        )

                        if caller != "dmodem" or answerer != "dmodem":
                            with self.assertRaises(ValueError):
                                build_software_plan(
                                    config(), options,
                                )
                            continue

                        plan = build_software_plan(
                            config(), options,
                        )

                        self.assertEqual(
                            plan["client_mode"], mode,
                        )
                        self.assertEqual(
                            plan["server_mode"], mode,
                        )
                        self.assertEqual(
                            plan["error_control_policy"],
                            "auto",
                        )
                        self.assertEqual(
                            native_software_ec_policy(
                                caller, mode,
                            ),
                            "raw",
                        )
                        self.assertTrue(
                            requires_answerer_data_ready(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            v22_raw_profile(
                                caller, answerer, mode,
                            )
                        )
                        self.assertFalse(
                            b212_raw_profile(
                                caller, answerer, mode,
                            )
                        )

        for mode in ("v22-1200", "v22bis", "b212"):
            self.assertEqual(
                native_software_ec_policy("dmodem", mode),
                "auto",
            )

    def test_zyx_software_matrix(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        self.assertEqual(MODES["zyx"], "ZYX")
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["zyx"],
            "AT+MS=ZYX",
        )

        backends = (
            "dmodem", "binmodem",
            "v90modem", "libv90modem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="zyx",
                    )

                    if caller != "dmodem" or answerer != "dmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "zyx",
                    )
                    self.assertEqual(
                        plan["server_mode"], "zyx",
                    )
                    self.assertEqual(
                        plan["error_control_policy"],
                        "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "zyx",
                        ),
                        "auto",
                    )
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "zyx",
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "zyx",
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "zyx",
                        )
                    )

    def test_vcvm_software_matrix(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        self.assertEqual(MODES["vcvm"], "VCVM")
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["vcvm"],
            "AT+MS=VCVM",
        )

        backends = (
            "dmodem", "binmodem",
            "v90modem", "libv90modem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="vcvm",
                    )

                    if caller != "dmodem" or answerer != "dmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "vcvm",
                    )
                    self.assertEqual(
                        plan["server_mode"], "vcvm",
                    )
                    self.assertEqual(
                        plan["error_control_policy"],
                        "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "vcvm",
                        ),
                        "auto",
                    )
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "vcvm",
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "vcvm",
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "vcvm",
                        )
                    )

    def test_v61_software_matrix(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        self.assertEqual(MODES["v61"], "V61")
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["v61"],
            "AT+MS=V61",
        )

        backends = (
            "dmodem", "binmodem",
            "v90modem", "libv90modem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v61",
                    )

                    if caller != "dmodem" or answerer != "dmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "v61",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v61",
                    )
                    self.assertEqual(
                        plan["error_control_policy"],
                        "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "v61",
                        ),
                        "auto",
                    )
                    self.assertFalse(
                        requires_answerer_data_ready(
                            caller, answerer, "v61",
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "v61",
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "v61",
                        )
                    )

    def test_v70_software_matrix(self):
        from dmodem import MODES
        from dmodem_caller import DModemCaller

        self.assertEqual(MODES["v70"], "34,1")
        self.assertEqual(
            DModemCaller.MODULATION_COMMANDS["v70"],
            "AT+MS=34,1",
        )

        backends = (
            "dmodem", "binmodem",
            "v90modem", "libv90modem",
        )

        for caller in backends:
            for answerer in backends:
                with self.subTest(
                    caller=caller,
                    answerer=answerer,
                ):
                    options = args(
                        modem=caller,
                        server=answerer,
                        mode="v70",
                    )

                    if caller != "dmodem" or answerer != "dmodem":
                        with self.assertRaises(ValueError):
                            build_software_plan(
                                config(), options,
                            )
                        continue

                    plan = build_software_plan(
                        config(), options,
                    )

                    self.assertEqual(
                        plan["client_mode"], "v70",
                    )
                    self.assertEqual(
                        plan["server_mode"], "v70",
                    )
                    self.assertEqual(
                        plan["error_control_policy"],
                        "auto",
                    )
                    self.assertEqual(
                        native_software_ec_policy(
                            caller, "v70",
                        ),
                        "auto",
                    )
                    self.assertTrue(
                        requires_answerer_data_ready(
                            caller, answerer, "v70",
                        )
                    )
                    self.assertFalse(
                        v22_raw_profile(
                            caller, answerer, "v70",
                        )
                    )
                    self.assertFalse(
                        b212_raw_profile(
                            caller, answerer, "v70",
                        )
                    )

    def test_v70_configuration_readback(self):
        from dmodem_caller import DModemCaller

        native = DModemCaller(
            ROOT / "unused", ROOT, 15060, 90,
            mode="v70",
        )

        def at_ok(*args, **kwargs):
            responses = {
                "AT+A8E?": "+A8E: 1,1,0,1",
                "AT+DSVD?": "+DSVD: 1",
            }

            if args[1] in responses:
                kwargs["lines"].extend(
                    [responses[args[1]], "OK"]
                )

        with patch(
            "dmodem_caller.at",
            side_effect=at_ok,
        ) as command:
            native.initialize()

        commands = [
            call.args[1]
            for call in command.call_args_list
        ]

        self.assertEqual(
            commands,
            [
                "AT", "ATE0Q0V1", "ATX3",
                "AT+MS=34,1", "AT+MS?",
                "ATS0=0", "ATS7=90", "AT+MR=1", "AT+ER=1", "AT+DR=1",
                "AT+A8E=1,1,,1+DSVD=1",
                "AT+A8E?", "AT+DSVD?",
            ],
        )

        def at_bad(*args, **kwargs):
            if args[1] == "AT+A8E?":
                kwargs["lines"].extend(
                    ["+A8E: 1,1,0,1", "OK"]
                )

            if args[1] == "AT+DSVD?":
                kwargs["lines"].extend(
                    ["+DSVD: 0", "OK"]
                )

        with patch(
            "dmodem_caller.at",
            side_effect=at_bad,
        ):
            with self.assertRaises(RuntimeError):
                native.initialize()

    def test_explicit_dmodem_software_ec_matrix(self):
        backends = (
            "dmodem", "v90modem",
            "libv90modem", "binmodem",
        )

        for caller in backends:
            for answerer in backends:
                for mode in ("v32bis", "v34", "v90", "v92"):
                    for policy in ("raw", "lapm"):
                        options = args(
                            modem=caller,
                            server=answerer,
                            mode=mode,
                            error_control=policy,
                        )

                        with self.subTest(
                            caller=caller,
                            answerer=answerer,
                            mode=mode,
                            policy=policy,
                        ):
                            if (
                                caller == answerer == "dmodem"
                                and mode in ("v32bis", "v34")
                                or (caller == answerer == "libv90modem"
                                    and ((mode in ("v34", "v90", "v92") and policy == "lapm")
                                         or (mode == "v32bis" and policy == "raw")))
                                or (caller == answerer == "binmodem" and mode in ("v32bis","v34") and policy == "lapm")
                            ):
                                plan = build_software_plan(
                                    config(), options,
                                )
                                self.assertEqual(
                                    plan["error_control_policy"],
                                    policy,
                                )
                            else:
                                with self.assertRaises(ValueError):
                                    build_software_plan(
                                        config(), options,
                                    )

    def test_dmodem_explicit_native_ec(self):
        from dmodem_caller import DModemCaller

        for policy, setting in (
            ("raw", "1,0,1"),
            ("lapm", "3,3,5"),
        ):
            with self.subTest(policy=policy):
                caller = DModemCaller(
                    ROOT / "unused",
                    ROOT, 15060, 90,
                    mode="v34",
                )

                def reply(*args, **kwargs):
                    command = args[1]
                    lines = kwargs["lines"]

                    if command == "AT+ES?":
                        lines.append("+ES: " + setting)
                    elif command == "AT+ER?":
                        lines.append("+ER: 1")

                    lines.append("OK")

                with patch(
                    "dmodem_caller.at",
                    side_effect=reply,
                ) as at:
                    fields = caller.configure_native_ec(policy)

                self.assertTrue(fields["error_control_applied"])
                self.assertEqual(
                    fields["error_control_requested"], policy,
                )
                self.assertEqual(
                    fields["error_control_setting"], setting,
                )
                self.assertEqual(
                    [c.args[1] for c in at.call_args_list],
                    [
                        "AT+ES=" + setting,
                        "AT+ES?",
                        "AT+ER=1",
                        "AT+ER?",
                    ],
                )

                with patch("dmodem_caller.at"):
                    with self.assertRaises(RuntimeError):
                        caller.configure_native_ec(policy)

    def test_invalid_options(self):
        for extra in (
            {"server": "unknown-backend"},
            {"modem": "unknown-originator"},
            {"mode": "unknown-modulation"},
            {"client_mode": "v92"},
            {"error_control": "raw"},
            {"error_control": "lapm"},
            {"dial": "99#"},
            {"peer_raw": True},
            {"wait": 20},
            {"online_diagnostics": True},
            {"window": 0},
            {"timeout": float("nan")},
            {"handshake_timeout": 256},
        ):
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError):
                    build_software_plan(config(), args(**extra))

    def test_bridge_bypass(self):
        with patch.object(serial_lease, "run_plain", return_value=0) as run:
            self.assertEqual(serial_lease.managed("dmodem", ["test"]), 0)
            run.assert_called_once_with(["test"])

    def test_dispatch(self):
        argv = ["lab", "dmodem", "v90modem", "--mode", "v34"]

        with patch.object(sys, "argv", argv):
            with patch.object(orchestrator, "load_config", return_value=config()):
                with patch.object(
                    orchestrator,
                    "execute_one",
                    return_value=({"success": True}, True, "test.tgz"),
                ) as execute:
                    self.assertEqual(orchestrator.main(), 0)

        self.assertEqual(execute.call_args.args[1]["kind"], "software")

    def test_repetition(self):
        report = {
            "kind": "software",
            "success": True,
            "hangup_confirmed": True,
            "client": {"returncode": 0},
            "server": {"returncode": 0},
        }

        self.assertIsNone(stop_reason(report, True))

        result = repeat_calls(
            2, 0,
            lambda index: (report, True, "test.tgz"),
            notify=lambda message: None,
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["passed"], 2)

        report["success"] = False

        self.assertEqual(
            stop_reason(report, True),
            "software_call_failed",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
