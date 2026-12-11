"""Candidate bearer/media campaign; distinguish failed native qualification from missing evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

from importlib import import_module

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runners/common"))
from isdn_profiles import ISDN_PROFILES, AUTO_RATE_MODES, verify_isdn_connect

read_result = import_module("modulation-qualification").read_result
PIN = "eca65efb557680bd723bb46d3124465fc7dd9d9b"
CASES = [
    (mode, "auto" if profile[4] else "lapm" if profile[0] == 56000 else "raw", ())
    for mode, profile in ISDN_PROFILES.items()
] + [
    (mode, "raw", ("--isdn-auto-rate",)) for mode in sorted(AUTO_RATE_MODES)
] + [
    ("clear", "lapm", ("--srtp",)),
    ("clear", "lapm", ("--sip-red", "2", "--sip-jitter", "120")),
    ("varc", "auto", ("--sip-l16",)),
]


def require(value, message):
    if not value:
        raise RuntimeError(message)


def capture_valid(capture):
    return (capture.get("success") is True and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0
            and capture.get("tcpdump_kernel_dropped") == 0)


def run(directory, args):
    directory.mkdir()
    with (directory / "console.log").open("wb") as log:
        return subprocess.run([str(ROOT / "lab"), *args], cwd=ROOT,
                              stdout=log, stderr=subprocess.STDOUT,
                              env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode


def call(directory, mode, policy, flags):
    size = 256 if mode.startswith("v110") else 4096
    rc = run(directory, ["run", "dmodem", "dmodem", "--mode", mode,
                         "--error-control", policy, "--size", str(size),
                         "--handshake-timeout", "60", "--timeout", "120", *flags])
    report, plan, storage = read_result(directory)
    remote = report.get("answerer_result", {})
    require(report.get("plan") == plan and report.get("kind") == "software"
            and report.get("mode_requested") == mode and report.get("requested_bytes") == size
            and report.get("caller") == report.get("answerer") == "dmodem"
            and report.get("error_control_requested") == policy
            and type(report.get("success")) is bool and rc in (0, 1)
            and report["success"] == (rc == 0), "Inconsistent call report")
    require(report.get("server_ready") and report.get("dial_uri")
            and not report.get("interrupted") and remote.get("revision") == PIN
            and capture_valid(report.get("capture", {})), "Startup, provenance or capture failure")
    require(storage == "archived" and not report.get("server", {}).get("forced")
            and not report.get("client", {}).get("forced")
            and report.get("caller_returncode") == 0
            and report.get("answerer_returncode") in (0, 1), "Process or archive failure")
    if mode in ISDN_PROFILES:
        caller = report.get("caller_isdn_profile", {})
        peer = remote.get("isdn_profile", {})
        rate, speed, bearer, b2, link = ISDN_PROFILES[mode]
        auto = "--isdn-auto-rate" in flags
        require(caller.get("configuration_verified") and peer.get("configuration_verified")
                and caller.get("cbst") == [speed, bearer, 0]
                and peer.get("cbst") == [0 if auto else speed, bearer, 0]
                and caller.get("b2") == peer.get("b2") == b2, "Missing ISDN control readback")
        if rc == 0:
            verify_isdn_connect(mode, report["connect"])
            verify_isdn_connect(mode, remote["connect"])
    if rc == 0:
        require(report.get("data_success") and report.get("hangup_confirmed")
                and report.get("answerer_byte_match"), "Incomplete payload evidence")
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED",
            "cli_rc": rc, "caller_connect": report.get("connect"),
            "answerer_connect": remote.get("connect"),
            "data_success": report.get("data_success"),
            "l16_verified": report.get("l16_verified"),
            "error": report.get("error"),
            "errors": {k: v for k, v in report.items() if k.endswith("_error")}}


def reference(directory, profile):
    rc = run(directory, ["protocol", profile])
    archives = list(directory.glob("protocol-*.tgz"))
    require(len(archives) == 1, "Missing or ambiguous protocol archive")
    with tarfile.open(archives[0], "r:gz") as tar:
        root = archives[0].name[:-4]
        report = json.load(tar.extractfile(root + "/result.json"))
        log = tar.extractfile(root + "/" + profile + "/reference-peer.log").read()
    result = report.get("profiles", {}).get(profile, {})
    require(report.get("revision") == PIN and report.get("production_unchanged")
            and log and capture_valid(result.get("capture", {}))
            and not result.get("error") and not result.get("cleanup_error")
            and not result.get("forced_cleanup") and not result.get("interrupted")
            and result.get("returncode") in (0, 1) and rc in (0, 1)
            and report.get("success") == (rc == 0), "Invalid reference evidence")
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED",
            "cli_rc": rc, "evidence": result.get("evidence")}


def main():
    output = ROOT / "artifacts/bearer-qualification"
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    cases = [(mode + "-" + policy + ("-" + flags[0][2:] if flags else ""),
              call, (mode, policy, flags)) for mode, policy, flags in CASES]
    cases += [("reference-" + profile, reference, (profile,))
              for profile in ("v150", "v152-red", "v152-ptime10", "srtp", "l16", "sip-tcp")]
    for name, function, args in cases:
        try:
            row = function(output / name, *args)
        except Exception as exc:
            row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
        row["case"] = name
        rows.append(row)
        print(json.dumps(row), flush=True)
        (output / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("\n### Digital bearer and SIP observations\n\n| Case | Result |\n| --- | --- |\n")
            for row in rows:
                stream.write(f"| {row['case']} | {row['status']} |\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
