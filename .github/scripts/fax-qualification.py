"""CI evidence gate for native and SIP fax tests, not upstream pass coercion."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runners/common"))
from fax_runner import PIN, capture_ok, inspect_target, selected
from qualification import require


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("native", "sip"))
    args = parser.parse_args()
    directory = ROOT / "artifacts" / ("fax-qualification-" + args.profile)
    directory.mkdir(parents=True, exist_ok=False)
    with (directory / "console.log").open("wb") as log:
        rc = subprocess.run([str(ROOT / "lab"), "fax", args.profile], cwd=ROOT,
                            stdout=log, stderr=subprocess.STDOUT,
                            env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
    archives = list(directory.glob("fax-*.tgz"))
    require(len(archives) == 1 and not archives[0].with_suffix("").exists(), "Missing verified archive")
    rows = []
    with tarfile.open(archives[0], "r:gz") as archive:
        prefix = archives[0].name[:-4]
        report = json.load(archive.extractfile(prefix + "/result.json"))
        require(report.get("kind") == "native-binmodem-fax" and report.get("profile") == args.profile
                and report.get("before") == report.get("after") and report["before"]["revision"] == PIN
                and report["before"]["production"]["modem-sip"]
                and report.get("lock_before") == report.get("lock_after") and report.get("lock_before")
                and not report.get("error") and not report.get("interrupted")
                and rc in (0, 1) and report.get("success") == (rc == 0)
                and set(report["tests"]) == set(selected(args.profile)), "Campaign infrastructure failure")
        for name, (_, _, count) in selected(args.profile).items():
            try:
                entry = report["tests"][name]
                require(not entry.get("error") and entry.get("build_rc") == 0 and entry.get("expected") == count,
                        "Native build/evidence failure")
                text = archive.extractfile(prefix + "/" + name + "/test.log").read().decode(errors="replace")
                native = inspect_target(name, text, count, entry["returncode"])
                require(native["execution_complete"] and all(entry.get(k) == v for k, v in native.items()),
                        "Incomplete native execution")
                if name == "t38_pair":
                    require(capture_ok(entry.get("capture", {})), "Missing or incomplete SIP/RTP/UDPTL capture")
                    require(any(m.isfile() and m.size > 24 and m.name.startswith(prefix + "/" + name + "/")
                                and m.name.endswith(".pcap") for m in archive.getmembers()), "PCAP absent")
                row = {"status": "PASS" if native["success"] else "QUALIFICATION_FAILED",
                       "passed": native["passed"], "expected": count, "failed": native["failed_names"]}
            except Exception as exc:
                row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
            row["target"] = name
            rows.append(row)
            print(json.dumps(row), flush=True)
    (directory / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("\n### BinModem fax\n\n| Target | Result | Cases |\n| --- | --- | --- |\n")
            for row in rows:
                stream.write(f"| {row['target']} | {row['status']} | {row.get('passed','-')}/{row.get('expected','-')} |\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
