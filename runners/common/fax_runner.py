# SPDX-License-Identifier: MIT
"""Qualify pinned native BinModem fax engines and real SIP document calls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle
from network_runner import inspect, snapshot
from packet_capture import PacketCapture
from qualification import install_cancel_handler, require, run_logged

# Source-derived counts at the frozen v2 candidate. Recording-dependent
# diagnostics and ignored performance measurements are intentionally excluded.
NATIVE = {
    "fax-lib": ("fax", "--lib", 204),
    "annex_f": ("fax", "annex_f", 13),
    "jbig": ("fax", "jbig", 7),
    "jpeg": ("fax", "jpeg", 11),
    "colour_fax": ("modem", "colour_fax", 8),
    "jbig_fax": ("modem", "jbig_fax", 3),
    "superg3_fax": ("modem", "superg3_fax", 11),
    "v17_fax": ("modem", "v17_fax", 5),
    "v27ter_fax": ("modem", "v27ter_fax", 3),
}
SIP = {"t38_pair": ("modem", "t38_pair", 3)}
SIP_CASES = {
    "a_fax_changes_from_audio_to_t38_and_its_pages_arrive_whole",
    "a_far_end_that_refuses_t38_gets_the_fax_as_audio",
    "an_end_that_offers_v34_still_takes_t38_when_the_far_end_asks",
}
PIN = "147ca40cab6ace0f09f6ce5868423a54fc8b486c"


def selected(profile):
    return dict(NATIVE if profile == "native" else SIP if profile == "sip" else {**NATIVE, **SIP})


def inspect_target(name, text, expected, rc):
    result = inspect(text, expected)
    completed = set(result["passed_names"]) | set(result["failed_names"])
    if name == "t38_pair":
        result["missing_required"] = sorted(SIP_CASES - completed)
    else:
        result["missing_required"] = []
    complete = (result["complete"] and not result["ignored"] and not result["missing_required"]
                and rc == (101 if result["failed"] else 0))
    result["execution_complete"] = bool(complete)
    result["success"] = bool(complete and result["success"])
    return result


def selftest():
    good = "\n".join("test " + n + " ... ok" for n in sorted(SIP_CASES))
    good += "\ntest result: ok. 3 passed; 0 failed; 0 ignored;\n"
    failed = good.replace("... ok", "... FAILED", 1).replace("ok. 3 passed; 0 failed", "FAILED. 2 passed; 1 failed")
    checks = [
        inspect_target("t38_pair", good, 3, 0)["success"],
        not inspect_target("t38_pair", good.replace("a_fax_changes", "unrelated"), 3, 0)["execution_complete"],
        not inspect_target("t38_pair", good, 3, 124)["execution_complete"],
        inspect_target("t38_pair", failed, 3, 101)["execution_complete"],
        not inspect_target("t38_pair", failed, 3, 101)["success"],
        not inspect_target("t38_pair", "test result: ok. 3 passed; 0 failed; 0 ignored;", 3, 0)["execution_complete"],
        sum(x[2] for x in selected("all").values()) == 268,
    ]
    print(f"Fax evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


def capture_ok(capture):
    return (capture.get("success") is True and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0 and capture.get("tcpdump_kernel_dropped") == 0)


def run(config, profile, timeout):
    repo = project_path(config["servers"]["binmodem"]["repository"])
    directory = new_bundle(config, "fax").resolve()
    report = {"kind": "native-binmodem-fax", "profile": profile, "tests": {}, "success": False}
    try:
        report["before"] = snapshot(repo)
        require(report["before"]["revision"] == PIN, "Unexpected BinModem pin")
        require(report["before"]["production"]["modem-sip"], "Build BinModem before qualification")
        lock = repo / "Cargo.lock"
        report["lock_before"] = hashlib.sha256(lock.read_bytes()).hexdigest()
        cargo = shutil.which("cargo")
        require(cargo, "Cargo unavailable")
        with tempfile.TemporaryDirectory(prefix="modemlab-fax-", dir="/tmp") as tmp:
            env = dict(os.environ, CARGO_TARGET_DIR=tmp, CARGO_TERM_COLOR="never")
            for key in list(env):
                if key.startswith(("FAX_", "RUST_TEST_")):
                    del env[key]
            for name, (crate, target, count) in selected(profile).items():
                item = directory / name
                item.mkdir()
                entry = {"expected": count, "success": False}
                report["tests"][name] = entry
                command = [cargo, "test", "--release", "--locked", "--offline", "-p", crate]
                command += ["--lib"] if target == "--lib" else ["--test", target]
                capture = None
                try:
                    entry["build_rc"] = run_logged([*command, "--no-run"], item / "build.log", repo, env, timeout)
                    require(entry["build_rc"] == 0, "Native target build failed")
                    if name == "t38_pair":
                        capture = PacketCapture(config, item, loopback=True)
                        capture.start()
                    entry["returncode"] = run_logged([*command, "--", "--test-threads=1"],
                        item / "test.log", repo, env, timeout)
                    entry.update(inspect_target(name, (item / "test.log").read_text(errors="replace"),
                                                count, entry["returncode"]))
                except Exception as exc:
                    entry["error"] = str(exc)
                finally:
                    if capture is not None:
                        entry["capture"] = capture.stop()
                print(json.dumps({"target": name, "passed": entry.get("passed"), "expected": count,
                                  "success": entry["success"], "error": entry.get("error")}), flush=True)
        report["after"] = snapshot(repo)
        report["lock_after"] = hashlib.sha256(lock.read_bytes()).hexdigest()
        report["success"] = bool(report["before"] == report["after"]
            and report["lock_before"] == report["lock_after"]
            and set(report["tests"]) == set(selected(profile))
            and all(v["success"] and not v.get("error") for v in report["tests"].values()))
        # Respect the existing optional capture policy for manual runs.
        # CI independently requires a complete, nonempty capture.
    except KeyboardInterrupt:
        report["interrupted"] = True
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        (directory / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    return 0 if archive_bundle(directory) == 0 and report["success"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("native", "sip", "all", "selftest"))
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if args.profile == "selftest":
        return 0 if selftest() else 1
    if args.timeout < 1:
        parser.error("timeout must be positive")
    install_cancel_handler()
    return run(load_config(), args.profile, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
