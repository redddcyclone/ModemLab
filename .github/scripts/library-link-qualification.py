"""Library link campaign: exact native test inventory and strict calls."""
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / "libv90modem"
PIN = "1078843fb7cf902b5b8ff89a15389e81de60d905"
TESTS = ("test_hdlc test_detect test_comp test_v44 test_lapm test_lapm_hst "
         "test_v42 test_v42_golden test_comp_out test_fcs test_mnp_frame test_mnppeer "
         "test_mnp test_mnp_xid test_ec_mnp test_ec_link test_ec_xid test_ec_hst test_ec_paths").split()
read_report = import_module("qualification-evidence").read_report


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def native(output):
    output.mkdir()
    library = REPO / "build/libv90modem.a"
    before = hashlib.sha256(library.read_bytes()).hexdigest()
    def revision():
        return subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    def clean():
        return not subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
    require(revision() == PIN and clean(), "Unexpected source")
    with tempfile.TemporaryDirectory(prefix="modemlab-lib-link-") as build:
        make = ["make", "-C", str(REPO / "v42"), "BUILD=" + build]
        listing = subprocess.check_output([*make, "--no-print-directory", "print-tests"], text=True).splitlines()
        expected = [str(Path(build) / name) for name in TESTS]
        require(listing == expected, "Native inventory mismatch")
        (output / "inventory.log").write_text("\n".join(listing) + "\n")
        with (output / "build.log").open("wb") as log:
            subprocess.run([*make, "-j4", "build-tests"], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
        results = {}
        for name in TESTS:
            exe = Path(build) / name
            require(exe.is_file() and os.access(exe, os.X_OK), "Missing executable " + name)
            with (output / (name + ".log")).open("wb") as log:
                rc = subprocess.run([str(exe)], cwd=REPO / "v42", stdout=log,
                                    stderr=subprocess.STDOUT, timeout=180).returncode
            require(rc in (0, 1), "Native process failure: " + name)
            results[name] = rc
        require(revision() == PIN and clean() and hashlib.sha256(library.read_bytes()).hexdigest() == before,
                "Source or production library changed")
    return {"status": "PASS" if all(rc == 0 for rc in results.values()) else "QUALIFICATION_FAILED",
            "passed": sum(rc == 0 for rc in results.values()), "expected": len(TESTS), "tests": results}


def call(directory, mode, profile, recovery="off", cleardown=False):
    directory.mkdir()
    size = 8192 if recovery != "off" else 4096
    command = [str(ROOT / "lab"), "run", "libv90modem", "libv90modem",
               "--mode", mode, "--error-control", "lapm", "--compression", profile,
               "--size", str(size), "--handshake-timeout", "90", "--timeout", "180",
               "--library-recovery", recovery]
    if cleardown:
        command.append("--library-cleardown")
    with (directory / "console.log").open("wb") as log:
        rc = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                            env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
    report = read_report(directory)
    peer = report.get("answerer_result", {})
    plan = report.get("plan", {})
    capture = report.get("capture", {})
    require(report.get("caller") == report.get("answerer") == "libv90modem"
            and report.get("mode_requested") == mode and report.get("requested_bytes") == size
            and plan.get("library_recovery", "off") == recovery
            and plan.get("library_cleardown", False) == cleardown
            and plan.get("error_control_policy") == "lapm" and plan.get("compression") == profile
            and peer.get("revision") == PIN and type(report.get("success")) is bool
            and rc in (0, 1) and report["success"] == (rc == 0), "Inconsistent report")
    require(report.get("server_ready") and report.get("dial_uri")
            and not report.get("interrupted") and not report.get("answerer_result_error")
            and not report.get("server", {}).get("forced") and not report.get("client", {}).get("forced")
            and report.get("caller_returncode") in (0, 1) and report.get("answerer_returncode") in (0, 1)
            and capture.get("success") and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0 and capture.get("tcpdump_kernel_dropped") == 0,
            "Call infrastructure or evidence failure")
    if rc == 0:
        require(report.get("compression_verified") is True and report.get("error_control_verified") is True
                and report.get("data_success") and report.get("answerer_byte_match")
                and report.get("hangup_confirmed"), "Incomplete strict call evidence")
    if rc == 0 and cleardown:
        require(report.get("library_cleardown_verified") is True and peer.get("dsp_end_reason") == 3,
                "Missing bilateral native cleardown evidence")
    if rc == 0 and recovery != "off":
        require(report.get("library_recovery_verified") is True, "Missing recovery evidence")
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED", "cli_rc": rc,
            "cleardown_verified": report.get("library_cleardown_verified"),
            "caller_cleardown": report.get("caller_cleardown"), "answerer_end_reason": peer.get("dsp_end_reason"),
            "caller_recovery": report.get("caller_recovery"), "answerer_recovery": peer.get("library_recovery"),
            "caller_compression": report.get("caller_compression"), "answerer_compression": peer.get("compression"),
            "caller_connect": report.get("connect"), "answerer_connect": peer.get("connect"),
            "error": report.get("error"), "errors": {k: v for k, v in report.items() if k.endswith("_error")}}


RECOVERY_TESTS = ("test_orig_retrain", "test_click_reneg", "api_test_reneg",
                  "api_test_restarts", "api_test_data_end", "api_test_line_events",
                  "api_test_rideout", "api_test_bearer")


def native_recovery(output):
    output.mkdir()
    library = REPO / "build/libv90modem.a"
    before = hashlib.sha256(library.read_bytes()).hexdigest()
    def source():
        return subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip(), subprocess.check_output(
            ["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=no"], text=True).strip()
    require(source() == (PIN, ""), "Unexpected recovery source")
    with tempfile.TemporaryDirectory(prefix="modemlab-lib-recovery-") as build:
        targets = [str(Path(build) / name) for name in RECOVERY_TESTS]
        with (output / "build.log").open("wb") as log:
            subprocess.run(["make", "-C", str(REPO), "BUILD=" + build, "-j4", *targets],
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1200)
        results = {}
        for name, target in zip(RECOVERY_TESTS, targets):
            require(Path(target).is_file() and os.access(target, os.X_OK), "Missing " + name)
            with (output / (name + ".log")).open("wb") as log:
                rc = subprocess.run([target], cwd=REPO, stdout=log,
                                    stderr=subprocess.STDOUT, timeout=300).returncode
            require(rc in (0, 1), "Native process failure: " + name)
            results[name] = rc
    require(source() == (PIN, "") and hashlib.sha256(library.read_bytes()).hexdigest() == before,
            "Source or production library changed")
    return {"status": "PASS" if all(rc == 0 for rc in results.values()) else "QUALIFICATION_FAILED",
            "passed": sum(rc == 0 for rc in results.values()), "expected": len(results), "tests": results}


def main():
    output = ROOT / "artifacts/library-link-qualification"
    output.mkdir(parents=True, exist_ok=False)
    cases = [("native-v42", native, ())] + [
        (f"{mode}-{profile}", call, (mode, profile))
        for mode in ("v34", "v90", "v92") for profile in ("none", "v42bis", "v44")]
    cases += [("native-recovery", native_recovery, ())] + [
        (f"{mode}-{action}", call, (mode, "none", action))
        for mode in ("v34", "v90", "v92") for action in ("retrain", "renegotiate")]
    cases += [(f"{mode}-cleardown", call, (mode, "none", "off", True))
              for mode in ("v34", "v90", "v92")]
    results = []
    for name, function, args in cases:
        try:
            row = function(output / name, *args)
        except Exception as exc:
            row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
        row["case"] = name
        results.append(row)
        print(json.dumps(row), flush=True)
        (output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
