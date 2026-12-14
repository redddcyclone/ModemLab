"""PPP configuration and DTE handoff tests without kernel PPP or modems."""
import argparse
import contextlib
import io
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runners/common"))
import ppp_server


def options(*argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", default="v90", nargs="?")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--echo", action="store_true")
    parser.add_argument("--expected-bytes", type=int)
    ppp_server.add_options(parser)
    args = parser.parse_args(argv)
    ppp_server.validate(args, parser)
    return args


class PPPTests(unittest.TestCase):
    def test_auth_and_addresses(self):
        a = options("--ppp", "--ppp-dns", "1.1.1.1", "--ppp-auth", "pap")
        cmd = ppp_server.arguments(a)
        self.assertIn("10.77.0.1:10.77.0.2", cmd)
        self.assertIn("require-pap", cmd)
        self.assertIn("auth", cmd)
        self.assertNotIn("noauth", cmd)
        self.assertEqual(cmd[-2:], ["ms-dns", "1.1.1.1"])
        self.assertIn("require-chap", ppp_server.arguments(options("--ppp")))
        self.assertIn("noauth", ppp_server.arguments(options("--ppp", "--ppp-auth", "none")))
        for args in (("--ppp", "--smoke"), ("--ppp", "--echo"), ("--ppp", "--expected-bytes", "1"),
                     ("--ppp", "--ppp-local", "10.77.0.2"), ("--ppp", "--ppp-repeat", "0"),
                     ("--ppp", "--ppp-dns", "bad"), ("--ppp", "clearmode")):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                options(*args)

    def test_ipcp_requires_both_expected_addresses(self):
        a = options("--ppp")
        text = "Using interface ppp1\nlocal  IP address 10.77.0.1\nremote IP address 10.77.0.2\n"
        self.assertEqual(ppp_server.evidence(text, a), {
            "established": True, "local_ip": "10.77.0.1", "peer_ip": "10.77.0.2", "interface": "ppp1"})
        self.assertFalse(ppp_server.evidence(text.replace("10.77.0.2", "10.77.0.3"), a)["established"])
        self.assertFalse(ppp_server.evidence("Using interface ppp1\n", a)["established"])

    def test_socket_binary_transport(self):
        a = options("--ppp")
        with tempfile.TemporaryDirectory() as path:
            # Stand-in process exercises the actual Popen stdin/stdout and logfd
            # plumbing. This does not claim to validate pppd or IPCP.
            code = ("import sys; "
                    "sys.stderr.write('Using interface ppp9\\nlocal  IP address 10.77.0.1\\nremote IP address 10.77.0.2\\n'); "
                    "sys.stderr.flush(); "
                    "data=sys.stdin.buffer.read(256); "
                    "sys.stdout.buffer.write(data[::-1]); sys.stdout.buffer.flush()")
            session = ppp_server.Session(a, Path(path), [sys.executable, "-c", code])
            session.socket_pair()
            peer = session.child.dup()
            session.close_child()
            peer.settimeout(5)
            try:
                session.start()
                payload = bytes(range(256))
                peer.sendall(payload)
                output = bytearray()
                while len(output) < len(payload):
                    chunk = peer.recv(256 - len(output))
                    self.assertTrue(chunk)
                    output.extend(chunk)
                self.assertEqual(output, payload[::-1])
                self.assertEqual(session.process.wait(timeout=5), 0)
            finally:
                peer.close()
                result = session.finish("pppd_exited")
            self.assertTrue(result["success"])

    def test_exit_without_ipcp_is_not_success(self):
        a = options("--ppp")
        with tempfile.TemporaryDirectory() as path:
            session = ppp_server.Session(a, Path(path), [sys.executable, "-c", "pass"])
            session.socket_pair()
            try:
                session.start()
                session.process.wait(timeout=5)
                result = session.finish("pppd_exited")
                self.assertFalse(result["success"])
                self.assertFalse(result["established"])
                self.assertEqual(session.finish("error"), result)
            finally:
                session.close_child()

    def test_repeat_arguments_are_isolated_and_failure_stops(self):
        a = options("--ppp", "--ppp-repeat", "3")
        calls = []
        def run(args):
            calls.append(args.echo)
            args.echo = True
            return 1 if len(calls) == 2 else 0
        with patch.object(ppp_server, "executable", return_value=["pppd"]):
            self.assertEqual(ppp_server.run_calls(a, run), 1)
        self.assertEqual(calls, [False, False])


if __name__ == "__main__":
    unittest.main(verbosity=2)
