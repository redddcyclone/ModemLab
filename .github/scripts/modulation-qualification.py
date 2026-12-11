"""Collect new native call observations without equating modem and CI success."""
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import sys
from importlib import import_module

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'runners/common'))
from call_evidence import pass_errors
read_report = import_module('qualification-evidence').read_report
CASES = [
    ("dmodem", "dmodem", "x2-symm", 4096),
    ("dmodem", "dmodem", "v34-aux", 16384),
    ("dmodem", "dmodem", "varc", 4096),
    ("dmodem", "binmodem", "varc", 4096),
    ("binmodem", "dmodem", "varc", 4096),
    ("dmodem", "dmodem", "varc-qam", 4096),
    ("dmodem", "dmodem", "varc-pcm", 4096),
    ("v90modem", "v90modem", "v91", 4096),
    ("binmodem", "binmodem", "v91", 4096),
    *[("binmodem", "binmodem", mode, 128) for mode in ("v23-600", "v23-reverse", "v23-reverse-600")],
    *[("v90modem", "v90modem", mode, 128 if mode == "v110-75" else 1024)
      for mode in ("clear", "v110-75", "v110-9600", "v110-38400", "v110-sync-9600", "v110-sync-14400", "v110-sync-38400", "v120", "v120-ack", "clear-56", "v120-56", "v120-ack-56", "v120-v42bis", "v120-v42bis-56", "v120-verify", "v120-verify-56")],
    *[(caller, answerer, mode, 256)
      for peer in ("dmodem", "binmodem", "v90modem")
      for caller, answerer in (("libv90modem", peer), (peer, "libv90modem"))
      for mode in ("v22-1200", "v32")],
    *[("libv90modem", "libv90modem", mode, 1024)
      for mode in ("v32bis-4800", "v32bis-7200", "v32bis-9600", "v32bis-12000", "v32bis-14400",)],
    ("libv90modem", "libv90modem", "v32terbo", 4096),
    ("libv90modem", "binmodem", "v32terbo", 4096),
    ("binmodem", "libv90modem", "v32terbo", 4096),
    ("libv90modem", "libv90modem", "vfc", 4096),
    ("libv90modem", "libv90modem", "hst-xid", 1024),
    ("libv90modem", "libv90modem", "x2", 4096),
    ("libv90modem", "libv90modem", "k56", 4096),
    *[("libv90modem", "libv90modem", mode, 8192) for mode in ("x2-31200", "k56-real", "k56-v2", "k56-60k")],
    ("libv90modem", "libv90modem", "v23-half", 128),
    ("libv90modem", "libv90modem", "v23-half-600", 128),
    ("libv90modem", "dmodem", "vfc", 4096),
    ("dmodem", "libv90modem", "vfc", 4096),
    *[("libv90modem", "libv90modem", mode, 256)
      for mode in ("v23c", "v23-600", "v23-reverse", "v23-reverse-600")],
]

def carrier(report, caller, answerer, mode):
    banners = [str(report.get("connect", "")),
               str(report.get("answerer_result", {}).get("connect", ""))]
    if caller == answerer == "dmodem" and mode == "v34-aux":
        return "BILATERAL_CARRIER_MATCH" if report.get("v34_aux_verified") else "FALLBACK_OR_UNCONFIRMED"
    from v90_bearer import PROFILES
    if caller == answerer == "v90modem" and mode in PROFILES:
        from v120_xid import MODES as XID_MODES
        verified = report.get("v90_bearer_verified") and (mode not in XID_MODES or report.get("v120_xid_verified"))
        return "BILATERAL_CARRIER_MATCH" if verified else "FALLBACK_OR_UNCONFIRMED"
    if caller == answerer == "binmodem" and mode == "v91":
        return "BILATERAL_CARRIER_MATCH" if report.get("binmodem_v91_verified") else "FALLBACK_OR_UNCONFIRMED"
    from bin_v23 import PROFILES as BIN_V23
    if caller == answerer == "binmodem" and mode in BIN_V23:
        return "BILATERAL_CARRIER_MATCH" if report.get("binmodem_v23_verified") else "FALLBACK_OR_UNCONFIRMED"
    from library_pcm import PROFILES as PCM_PROFILES
    if mode in PCM_PROFILES and caller == answerer == "libv90modem":
        return "BILATERAL_CARRIER_MATCH" if report.get("library_pcm_verified") else "FALLBACK_OR_UNCONFIRMED"
    if mode in ("x2", "k56") and caller == answerer == "libv90modem":
        token = r"x2" if mode == "x2" else r"k56(?:flex)?"
        matched = all(re.search(r"\bCONNECT\s+\d+/\d+\s+" + token + r"\b", t, re.I) for t in banners)
        return "BILATERAL_CARRIER_MATCH" if matched else "FALLBACK_OR_UNCONFIRMED"
    if mode == "hst-xid":
        return "BILATERAL_HST_XID_MNP" if report.get("hst_xid_verified") else "FALLBACK_OR_UNCONFIRMED"
    import library_legacy
    if library_legacy.required({"modem":caller,"server_name":answerer,"client_mode":mode}):
        if not report.get("library_legacy_verified"):
            return "FALLBACK_OR_UNCONFIRMED"
        return "BILATERAL_CARRIER_MATCH" if caller == answerer else "LIBRARY_CARRIER_MATCH"
    if mode in ("v32terbo", "vfc"):
        native = [t for b,t in zip((caller,answerer),banners) if b=="libv90modem"]
        def matches(t):
            if mode=="vfc":
                return bool(re.search(r"\bV\.?FC\b",t,re.I))
            m=re.search(r"\b(\d+)/(\d+)\s+V\.?32bis\b",t,re.I)
            return bool(m and all(int(rate) in (16800,19200) for rate in m.groups()))
        if native and all(matches(t) for t in native):
            return "BILATERAL_CARRIER_MATCH" if len(native)==2 else "LIBRARY_CARRIER_MATCH"
        return "FALLBACK_OR_UNCONFIRMED"
    if mode in ("v23-half", "v23-half-600"):
        return "BILATERAL_SWITCHED_CARRIER" if report.get("v23_half_verified") else "FALLBACK_OR_UNCONFIRMED"
    if mode.startswith("v23"):
        fast = 600 if mode.endswith("600") else 1200
        rates = (fast, 75) if "reverse" in mode else (75, fast)
        parsed = [re.search(r"(\d+)/(\d+)\s+V\.?23", t, re.I) for t in banners]
        if all(parsed) and tuple(map(int, parsed[0].groups())) == rates and tuple(map(int, parsed[1].groups())) == rates[::-1]:
            return "BILATERAL_CARRIER_MATCH"
        return "FALLBACK_OR_UNCONFIRMED"
    return "UNCONFIRMED"

def read_result(directory):
    archives = list(directory.glob("software-call-*.tgz"))
    sources = [p for p in directory.glob("software-call-*") if p.is_dir()]
    if len(archives) == 1 and not sources:
        path = archives[0]
        with tarfile.open(path, "r:gz") as tar:
            root = path.name[:-4]
            report = json.load(tar.extractfile(root + "/result.json"))
            plan = json.load(tar.extractfile(root + "/plan.json"))
        return report, plan, "archived"
    if not archives and len(sources) == 1:
        return (json.loads((sources[0] / "result.json").read_text()),
                json.loads((sources[0] / "plan.json").read_text()), "retained")
    raise RuntimeError("Missing or ambiguous call evidence")

def main():
    output = ROOT / "artifacts/modulation-qualification"
    output.mkdir(parents=True, exist_ok=False)
    results = []
    failed = False
    for caller, answerer, mode, size in CASES:
        key = f"{caller}--{answerer}--{mode}"
        directory = output / key
        directory.mkdir()
        command = [str(ROOT / "lab"), "run", caller, answerer, "--mode", mode,
                   "--error-control", "auto", "--size", str(size), "--timeout", "180"]
        row = {"case": key, "command": command}
        try:
            with (directory / "console.log").open("wb") as log:
                rc = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
            row["cli_rc"] = rc
            report, plan, storage = read_result(directory)
            if (type(report.get("success")) is not bool or report.get("plan") != plan
                    or report.get("caller") != caller or report.get("answerer") != answerer
                    or report.get("mode_requested") != mode or report.get("requested_bytes") != size
                    or rc not in (0, 1) or (rc == 0 and not report["success"])):
                raise RuntimeError("Inconsistent result")
            row.update(evidence=storage, success=report["success"],
                       caller_connect=report.get("connect"),
                       answerer_connect=report.get("answerer_result", {}).get("connect"),
                       data_success=report.get("data_success"),
                       hangup_confirmed=report.get("hangup_confirmed"),
                       error=report.get("error"),
                       errors={k: v for k, v in report.items() if k.endswith("_error")})
            if not report.get("server_ready") or not report.get("dial_uri"):
                row["status"] = "INTEGRATION_OR_STARTUP_FAILURE"
                failed = True
            elif report["success"] and rc == 0 and storage == "archived":
                if read_report(directory) != report or pass_errors(report, plan):
                    raise RuntimeError("Incomplete positive call evidence")
                capture = report.get("capture", {})
                if not (capture.get("success") is True and capture.get("packets", 0) > 0
                        and capture.get("truncated_packets") == 0 and capture.get("tcpdump_kernel_dropped") == 0):
                    raise RuntimeError("Missing or incomplete capture")
                row["status"] = "PAYLOAD_PASS"
            elif storage == "retained" and not report.get("server", {}).get("forced") and not report.get("client", {}).get("forced"):
                row["status"] = "ARCHIVE_FAILURE"
                failed = True
            elif storage == "retained":
                row["status"] = "INCOMPLETE_TEARDOWN"
            else:
                row["status"] = "QUALIFICATION_FAILED"
            row["carrier"] = carrier(report, caller, answerer, mode)
            row["carrier_confirmed"] = row["status"] == "PAYLOAD_PASS" and row["carrier"] in (
                "BILATERAL_HST_XID_MNP", "BILATERAL_SWITCHED_CARRIER", "BILATERAL_CARRIER_MATCH")
            if row["status"] == "PAYLOAD_PASS" and not row["carrier_confirmed"]:
                row["status"] = "PAYLOAD_PASS_CARRIER_UNCONFIRMED" if row["carrier"] != "LIBRARY_CARRIER_MATCH" else "PAYLOAD_PASS_LIBRARY_CARRIER_ONLY"
        except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
            row.update(status="EVIDENCE_FAILURE", error=str(exc))
            failed = True
        results.append(row)
        print(json.dumps(row), flush=True)
        (output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("\n### New modulation observations\n\n| Route | Result | Carrier evidence |\n| --- | --- | --- |\n")
            for row in results:
                stream.write(f"| {row['case']} | {row['status']} | {row.get('carrier', '-')} |\n")
    return int(failed)

if __name__ == "__main__":
    raise SystemExit(main())
