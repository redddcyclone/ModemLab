"""Preserve strict link qualification, gate CI on execution and evidence."""
import json
import os
from pathlib import Path
import subprocess
import tarfile
from importlib import import_module

ROOT = Path(__file__).resolve().parents[2]
read_report = import_module("qualification-evidence").read_report
PIN = "eca65efb557680bd723bb46d3124465fc7dd9d9b"
NATIVE = {"link": {"link_test": 63},
          "recovery": {"core_test": 6, "v34_b1_test": 3},
          "ppp-sync": {"clear_call_test": 1}}
CALLS = [
    ("mnp7", "mnp", ["--compression", "mnp7"]),
    ("mnp5", "mnp", ["--compression", "mnp5"]),
    ("mnp10-native", "mnp", ["--compression", "none", "--mnp10", "native"]),
    ("mnp10-upgrade", "auto", ["--mnp10", "upgrade"]),
    ("v42bis", "lapm", ["--compression", "v42bis"]),
    ("v44", "lapm", ["--compression", "v44"]),
    ("zstd", "lapm", ["--compression", "zstd"]),
    ("adc", "lapm", ["--compression", "adc"]),
]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(directory, args):
    directory.mkdir()
    with (directory / "console.log").open("wb") as log:
        return subprocess.run([str(ROOT / "lab"), *args], cwd=ROOT,
                              stdout=log, stderr=subprocess.STDOUT,
                              env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode


def native(directory, profile, expected=None):
    expected = NATIVE[profile] if expected is None else expected
    rc = run(directory, ["line", profile, "--allow-fetch"])
    archives = list(directory.glob("line-*.tgz"))
    require(len(archives) == 1 and not archives[0].with_suffix("").exists(),
            "Missing completed native archive")
    with tarfile.open(archives[0], "r:gz") as tar:
        root = archives[0].name[:-4]
        report = json.load(tar.extractfile(root + "/result.json"))
        members = {m.name for m in tar.getmembers() if m.isfile() and m.size}
    require(report.get("revision") == PIN and report.get("profile") == profile
            and report.get("source_unchanged") and report.get("production_unchanged")
            and not report.get("error") and not report.get("interrupted")
            and report.get("configure_rc") == 0 and rc in (0, 1)
            and report.get("success") == (rc == 0), "Native infrastructure failure")
    entries = report.get("tests", {})
    require(set(entries) == set(expected), "Unexpected native targets")
    for name, count in expected.items():
        entry = entries[name]
        require(not entry.get("error") and entry.get("build_rc") == 0
                and entry.get("expected") == count and not entry.get("missing")
                and not entry.get("unexpected") and entry.get("returncode") in (0, 1)
                and len(entry.get("cases", {})) == count
                and set(entry["cases"].values()) <= {"passed", "failed"},
                "Incomplete native test evidence: " + name)
        for suffix in (".xml", "-console.log", "-inventory.log"):
            require(root + "/" + name + suffix in members, "Missing native evidence: " + name + suffix)
        passed = sum(v == "passed" for v in entry["cases"].values())
        require(entry.get("passed") == passed
                and entry["success"] == (passed == count and entry["returncode"] == 0)
                and (entry["returncode"] == 0) == (passed == count),
                "Native status mismatch: " + name)
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED",
            "cli_rc": rc, "passed": sum(x["passed"] for x in entries.values()),
            "expected": sum(expected.values()),
            "failed": [case for x in entries.values()
                       for case, status in x["cases"].items() if status == "failed"]}


def call(directory, policy, flags):
    rc = run(directory, ["run", "dmodem", "dmodem", "--mode", "v34",
                         "--error-control", policy, "--size", "4096",
                         "--handshake-timeout", "60", "--timeout", "120", *flags])
    report = read_report(directory)
    peer = report.get("answerer_result", {})
    plan = report.get("plan", {})
    capture = report.get("capture", {})
    compression = flags[flags.index("--compression")+1] if "--compression" in flags else "auto"
    mnp10 = flags[flags.index("--mnp10")+1] if "--mnp10" in flags else "off"
    require(report.get("kind") == "software" and report.get("caller") == report.get("answerer") == "dmodem"
            and report.get("mode_requested") == "v34" and report.get("requested_bytes") == 4096
            and plan.get("error_control_policy") == policy and plan.get("compression") == compression
            and plan.get("mnp10") == mnp10 and peer.get("revision") == PIN
            and type(report.get("success")) is bool and rc in (0, 1)
            and report["success"] == (rc == 0), "Inconsistent call report")
    require(report.get("server_ready") and report.get("dial_uri")
            and not report.get("interrupted") and not report.get("answerer_result_error")
            and not report.get("server", {}).get("forced") and not report.get("client", {}).get("forced")
            and report.get("caller_returncode") == 0 and report.get("answerer_returncode") in (0, 1)
            and capture.get("success") and capture.get("packets", 0) > 0
            and capture.get("truncated_packets") == 0 and capture.get("tcpdump_kernel_dropped") == 0,
            "Call infrastructure/evidence failure")
    if compression != "auto":
        require(report.get("caller_compression_configuration", {}).get("configuration_verified")
                and peer.get("compression_configuration", {}).get("configuration_verified"),
                "Missing compression control evidence")
    if mnp10 != "off":
        require(report.get("caller_mnp10_configuration", {}).get("configuration_verified")
                and peer.get("mnp10_configuration", {}).get("configuration_verified"),
                "Missing MNP10 control evidence")
    if rc == 0:
        require(report.get("data_success") and report.get("answerer_byte_match")
                and report.get("hangup_confirmed"), "Incomplete payload evidence")
        if compression != "auto":
            require(report.get("caller_compression", {}).get("verified")
                    and peer.get("compression", {}).get("verified"), "Missing compression evidence")
        if mnp10 != "off":
            require(report.get("mnp10_verified"), "Missing MNP10 evidence")
    return {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED", "cli_rc": rc,
            "caller_connect": report.get("connect"), "answerer_connect": peer.get("connect"),
            "error": report.get("error"), "errors": {k: v for k, v in report.items() if k.endswith("_error")}}


def main():
    output = ROOT / "artifacts/link-qualification"
    output.mkdir(parents=True, exist_ok=False)
    cases = [(name, native, (name,)) for name in NATIVE]
    cases += [(name, call, (policy, flags)) for name, policy, flags in CALLS]
    rows = []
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
            stream.write("\n### Link and recovery qualification\n\n| Case | Status | Native pass count |\n| --- | --- | --- |\n")
            for row in rows:
                count = f"{row['passed']}/{row['expected']}" if "passed" in row else "-"
                stream.write(f"| {row['case']} | {row['status']} | {count} |\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
