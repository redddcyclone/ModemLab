"""Summary tests without modem hardware or upstream builds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runners/common"))
from call_summary import details, endpoint, format_call, format_series, enable_reporting
from call_series import attempt_summary


class SummaryTests(unittest.TestCase):
    def test_native_direction_order(self):
        self.assertEqual(endpoint({"connect": "CONNECT 31200/49333 V.90"}, "libv90modem")["tx_bps"], 31200)
        self.assertEqual(endpoint({"connect": "CONNECT 31200/49333 V.90"}, "binmodem")["tx_bps"], 49333)

    def test_physical_to_libv90modem_prefixless_banner(self):
        plan = {"modem": "courier", "server_name": "libv90modem", "server_mode": "v90"}
        report = {"success": True,
                  "client": {"result": {"connected": True, "connect": "CONNECT 45333/ARQ/V90/LAPM/V42BIS"}},
                  "server": {"result": {"connect": "45333/26400 V.90"}}}
        d = details(report, plan)
        self.assertEqual(d["downstream"]["bps"], 45333)
        self.assertEqual(d["upstream"]["bps"], 26400)
        out = format_call(d, True, "call.tgz")
        self.assertIn("45,333 bps (answerer)", out)
        self.assertIn("26,400 bps (answerer)", out)

    def test_summary_columns(self):
        plan = {"modem": "courier", "server_name": "libv90modem", "server_mode": "v90"}
        report = {"success": True, "elapsed_seconds": 51.86, "error": "example",
                  "client": {"result": {"connected": True, "connect": "CONNECT 45333/ARQ/V90/LAPM/V42BIS"}},
                  "server": {"result": {"connect": "45333/26400 V.90"}}}
        out = format_call(details(report, plan), True, "call.tgz")
        fields = [line for line in out.splitlines() if line and not line.startswith("=")]
        self.assertIn("Answerer CONNECT:  45333/26400 V.90", fields)
        self.assertEqual(len(fields), 20)
        for line in fields:
            label, value = line.split(":", 1)
            self.assertTrue(value.startswith(" "), line)
            self.assertEqual(len(label) + 1 + len(value) - len(value.lstrip(" ")), 19, line)
        manual = {"kind": "manual", "success": True, "server": {"result": {"connected": True}}}
        out = format_call(details(manual, plan), True, "call.tgz")
        self.assertIn("Data:              manual session; no verified roundtrip", out)

    def test_physical_to_dmodem(self):
        plan = {"modem": "courier", "server_name": "dmodem", "server_mode": "v90", "size": 4096}
        report = {"success": True, "elapsed_seconds": 31.2,
                  "client": {"result": {"connected": True, "connect": "CONNECT 49333/ARQ/V90/LAPM/V42BIS",
                             "hangup_confirmed": True, "roundtrip": {"verified_bytes": 4096, "hash_match": True,
                             "upload_bps": 23000, "download_bps": 23000}}},
                  "server": {"result": {"connect": "CONNECT 31200", "connect_reports": ["+MCR: V90", "+MRR: 49333,31200"]}},
                  "capture": {"status": "ok"}}
        d = details(report, plan)
        self.assertEqual(d["downstream"]["bps"], 49333)
        self.assertEqual(d["upstream"]["bps"], 31200)
        out = format_call(d, True, "call.tgz")
        for part in ("PASS", "49,333 bps", "31,200 bps", "23,000 bps", "4,096 / 4,096", "call.tgz"):
            self.assertIn(part, out)
        self.assertIn("ARCHIVE FAILED", format_call(d, False, "call"))

    def test_missing_and_conflicting(self):
        plan = {"modem": "libv90modem", "server_name": "binmodem", "server_mode": "v90"}
        report = {"kind": "software", "connect": "CONNECT 31200/49333 V.90", "connected": True,
                  "server": {"result": {"connect": "CONNECT 31200/48000 V.90"}}, "error": "NO CARRIER"}
        d = details(report, plan)
        self.assertIsNone(d["downstream"]["bps"])
        self.assertEqual(d["upstream"]["bps"], 31200)
        out = format_call(d, True, "call.tgz")
        self.assertIn("conflicting reports", out)
        self.assertIn("NO CARRIER", out)
        self.assertIn("FAILED", out)
        self.assertIsNone(endpoint({"connect": "CONNECT 115200"}, None)["rx_bps"])
        self.assertIsNone(endpoint({"connect_reports": ["+MRR: 33600"]}, "v90modem")["rx_bps"])

    def test_manual_and_series(self):
        report = {"kind": "manual", "success": True, "server": {"result": {"connected": True}}}
        d = details(report, {"server_name": "dmodem"})
        self.assertIn("no verified roundtrip", format_call(d, True, "call.tgz"))
        entry = attempt_summary(1, {"success": False, "error": "BUSY"}, True, "call.tgz")
        summary = {"completed_attempts": 1, "requested_attempts": 2, "passed": 0, "failed": 1,
                   "not_executed": 1, "attempts": [entry], "stop_reason": "supervision_error"}
        self.assertIn("BUSY", format_series(summary, True, "series.tgz"))
        self.assertIn("Not run: 1", format_series(summary, True, "series.tgz"))

    def test_reporting_rejection_is_optional(self):
        calls = []
        def command(cmd):
            calls.append(cmd)
            raise RuntimeError("ERROR")
        enable_reporting(command)
        self.assertEqual(calls, ["AT+MR=1", "AT+ER=1", "AT+DR=1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
