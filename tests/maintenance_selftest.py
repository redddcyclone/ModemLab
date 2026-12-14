# SPDX-License-Identifier: MIT
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runners/common"))
from qualification import direct_environment, require, run_logged
from lab_cli import new_bundle, archive_bundle
from v92_profiles import configure, observe
from capabilities import report
from build_receipts import receipt_status, build


class Maintenance(unittest.TestCase):
    def test_x2_host_render(self):
        from x2_host import selftest
        self.assertTrue(selftest())

    def test_environment(self):
        old = {"DSP_V92": "0", "SIP_RED": "3", "DMODEM_NVRAM": "old", "PATH": "ok"}
        for role in ("caller", "answerer"):
            env = direct_environment(old)
            self.assertEqual(env, {"PATH": "ok"})
            configure("quick", role, env)
            self.assertEqual(env["DSP_V92"], "1")
            self.assertEqual(env["DSP_V92_QC"], "1")
        self.assertEqual(old["DSP_V92"], "0")

    def test_moh_dynamic_rates(self):
        log = ("v34: V.92 connect 32000/48000\n"
               "v34: modem-on-hold request\n"
               "v34: MHack, T1 60 s: granted\n"
               "v34: V.92 back from hold, 32000/48000\n")
        self.assertTrue(observe("moh-caller-grant", "caller", log)["verified"])
        self.assertFalse(observe("moh-caller-grant", "caller", log.replace("hold, 32000", "hold, 41333"))["verified"])
        self.assertFalse(observe("moh-caller-grant", "caller", log.split("\n", 1)[1])["verified"])

    def test_require(self):
        with self.assertRaises(RuntimeError):
            require(False, "missing")

    def test_timeout_and_descendant(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            code = ("import subprocess,sys,time; "
                    "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); "
                    "print(c.pid,flush=True);time.sleep(60)")
            rc = run_logged([sys.executable, "-c", code], p / "run.log", p, os.environ, 2)
            self.assertEqual(rc, 124)
            pid = int((p / "run.log").read_text().splitlines()[0])
            stat = Path(f"/proc/{pid}/stat")
            self.assert_process_stopped(stat)

    def assert_process_stopped(self, stat):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                if stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    return
            except FileNotFoundError:
                return
            time.sleep(0.05)
        self.fail(f"Process still alive: {stat}")

    def test_sigterm_cancels_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            code = ("from qualification import install_cancel_handler, run_logged; "
                    "from pathlib import Path; import os, sys; install_cancel_handler(); "
                    "run_logged([sys.executable,'-c','import os,time;print(os.getpid(),flush=True);time.sleep(60)'], Path('child.log'), Path('.'), os.environ, 60)")
            env = dict(os.environ, PYTHONPATH=str(ROOT / "runners/common"))
            with subprocess.Popen([sys.executable, "-c", code], cwd=p, env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
                try:
                    log = p / "child.log"
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and (not log.exists() or not log.stat().st_size):
                        time.sleep(0.05)
                    pid = int(log.read_text().strip())
                    process.send_signal(signal.SIGTERM)
                    self.assertNotEqual(process.wait(timeout=5), 0)
                    self.assert_process_stopped(Path(f"/proc/{pid}/stat"))
                finally:
                    if process.poll() is None:
                        process.kill()

    def test_capabilities(self):
        result = report()
        self.assertEqual(result["pairs"], 16)
        self.assertEqual(result["routes"], 327)
        routes = {(p["caller"], p["answerer"]): p["modes"] for p in result["pair_modes"]}
        for mode in ("hst-xid", "v23-half", "v23-half-600"):
            self.assertEqual([pair for pair, modes in routes.items() if mode in modes],
                             [("libv90modem", "libv90modem")])
        self.assertEqual(result["scope"], "accepted_by_planner_not_qualification")

    def test_receipt_status(self):
        state = {"revision": "abc", "pin": "abc", "tracked_changes": "", "binary_sha256": "123"}
        self.assertEqual(receipt_status(state, None), "unrecorded")
        self.assertEqual(receipt_status(state, {"state": state.copy()}), "recorded_build")
        self.assertEqual(receipt_status(dict(state, binary_sha256="456"), {"state": state}), "stale_receipt")
        self.assertEqual(receipt_status(dict(state, revision="def"), None), "source_mismatch")

    def test_build_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = {"revision": "abc", "pin": "abc", "tracked_changes": "", "binary_sha256": None}
            new = dict(old, binary_sha256="123")
            with patch("build_receipts.snapshot", side_effect=[old, new]), patch("build_receipts.subprocess.run", return_value=subprocess.CompletedProcess([], 0)):
                self.assertEqual(build("dmodem", root), 0)
            receipt = root / "build/receipts/dmodem.json"
            self.assertTrue(receipt.is_file())
            with patch("build_receipts.snapshot", return_value=new), patch("build_receipts.subprocess.run", return_value=subprocess.CompletedProcess([], 1)):
                self.assertEqual(build("dmodem", root), 1)
            self.assertFalse(receipt.exists())

    def test_v92_physical_controls(self):
        from v92_profiles import pcm_offer, client_qc_commands, answer_training, add_pcm_option
        import argparse
        self.assertTrue(pcm_offer("v90modem", "v92"))
        self.assertFalse(pcm_offer("v90modem", "v92", False))
        self.assertFalse(pcm_offer("dmodem", "v92"))
        self.assertFalse(pcm_offer("v90modem", "v90"))
        with self.assertRaises(ValueError):
            pcm_offer("dmodem", "v92", True)
        with self.assertRaises(ValueError):
            pcm_offer("v90modem", "v90", False)
        self.assertEqual(client_qc_commands("agere", "quick"), ["AT+PQC=0", "AT+PSS=0"])
        self.assertEqual(client_qc_commands("agere", "phase1"), ["AT+PQC=1", "AT+PSS=0"])
        self.assertEqual(client_qc_commands("agere", "full"), ["AT+PQC=3", "AT+PSS=0"])
        with self.assertRaises(ValueError):
            client_qc_commands("agere", "short")
        with self.assertRaises(ValueError):
            client_qc_commands("courier", "quick")
        self.assertEqual(answer_training("dmodem", "v92", "short"), "short")
        self.assertEqual(answer_training("binmodem", "v92", "quick"), "quick")
        self.assertEqual(answer_training("libv90modem", "v92", "full"), "full")
        with self.assertRaises(ValueError):
            answer_training("binmodem", "v92", "short")
        parser = argparse.ArgumentParser()
        add_pcm_option(parser)
        self.assertIsNone(parser.parse_args([]).pcm_upstream)
        self.assertFalse(parser.parse_args(["--no-pcm-upstream"]).pcm_upstream)

    def test_readable_bundle_names(self):
        from datetime import datetime
        from lab_cli import route_prefix
        from serial_lease import managed_route
        servers = {"v90modem": {}, "dmodem": {}}
        command = ["python", "/lab/orchestrator.py", "courier", "v90modem", "--mode=v92"]
        self.assertEqual(managed_route("courier", command, servers),
                         ("courier-to-v90modem-v92", "v90modem", "v92"))
        self.assertEqual(managed_route("courier", command[:4], servers),
                         ("courier-to-v90modem-v90", "v90modem", "v90"))
        self.assertEqual(managed_route("courier", ["python", "serial_probe.py", "courier"], servers),
                         ("courier", None, None))
        self.assertNotIn("/", route_prefix("../caller", "answerer"))
        stamp = datetime(2026, 12, 13, 13, 10, 56)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MODEMLAB_ARTIFACT_DIR": tmp}), patch("lab_cli.datetime") as clock:
            clock.now.return_value = stamp
            prefix = "courier-to-v90modem-v92"
            first = new_bundle({}, prefix)
            self.assertEqual(first.name, prefix + "-20261213-131056")
            self.assertEqual(first.stat().st_mode & 0o777, 0o700)
            second = new_bundle({}, prefix)
            self.assertEqual(second.name, first.name + "-02")
            self.assertEqual(archive_bundle(first), 0)
            third = new_bundle({}, prefix)
            self.assertEqual(third.name, first.name + "-03")
            self.assertTrue(first.with_name(first.name + ".tgz").is_file())

    def test_archive(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MODEMLAB_ARTIFACT_DIR": tmp}):
            p = Path(tmp) / "valuable"
            p.mkdir()
            (p / "data").write_text("keep")
            self.assertNotEqual(archive_bundle(p), 0)
            self.assertEqual((p / "data").read_text(), "keep")
            bundle = new_bundle({}, "maintenance")
            (bundle / "data").write_text("test")
            self.assertEqual(archive_bundle(bundle), 0)
            self.assertFalse(bundle.exists())
            with tarfile.open(str(bundle) + ".tgz") as archive:
                self.assertEqual(archive.extractfile(bundle.name + "/data").read(), b"test")


if __name__ == "__main__":
    unittest.main(verbosity=2)
