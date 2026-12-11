"""CI wrapper: complete native failure evidence is not an infrastructure failure."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runners/common"))
from network_runner import EXPECTED_COUNTS, REQUIRED, inspect

PIN = "147ca40cab6ace0f09f6ce5868423a54fc8b486c"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    output = ROOT / "artifacts/network-qualification"
    output.mkdir(parents=True, exist_ok=False)
    with (output / "console.log").open("wb") as log:
        rc = subprocess.run([str(ROOT / "lab"), "network", "all"], cwd=ROOT,
                            stdout=log, stderr=subprocess.STDOUT,
                            env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(output))).returncode
    archives = list(output.glob("network-*.tgz"))
    require(len(archives) == 1 and not archives[0].with_suffix("").exists(), "Missing verified archive")
    rows = []
    with tarfile.open(archives[0], "r:gz") as archive:
        root = archives[0].name[:-4]
        report = json.load(archive.extractfile(root + "/network-result.json"))
        require(report.get("profile") == "all" and not report.get("error") and not report.get("interrupted")
                and report.get("before") == report.get("after")
                and report["before"]["revision"] == PIN
                and rc in (0, 1) and report.get("success") == (rc == 0)
                and set(report["profiles"]) == set(EXPECTED_COUNTS), "Invalid network campaign evidence")
        production = report["before"]["production"]
        require(production.get("modem-sip"), "Missing production SIP binary")
        # Optional modem-pty remains covered by before/after equality.
        for profile, count in EXPECTED_COUNTS.items():
            try:
                entry = report["profiles"][profile]
                native = inspect(archive.extractfile(root + "/" + profile + ".log").read().decode(), count)
                require(entry.get("expected") == count and entry.get("complete") and native["complete"]
                        and not native["ignored"] and not entry.get("missing_required_tests")
                        and all(entry.get(k) == v for k,v in native.items() if k != "success")
                        and REQUIRED.get(profile, set()) <= set(native["passed_names"] + native["failed_names"]),
                        "Missing native cases or inconsistent log")
                require(entry["returncode"] == (101 if native["failed"] else 0)
                        and entry["success"] == native["success"], "Cargo process failure or status mismatch")
                row = {"status": "PASS" if entry["success"] else "QUALIFICATION_FAILED",
                       "passed": native["passed"], "expected": count, "failed": native["failed_names"]}
            except Exception as exc:
                row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
            row["profile"] = profile
            rows.append(row)
            print(json.dumps(row), flush=True)
    (output / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write("\n### Native PPP, proxy and dial-in qualification\n\n| Profile | Result | Cases |\n| --- | --- | --- |\n")
            for row in rows:
                stream.write(f"| {row['profile']} | {row['status']} | {row.get('passed','-')}/{row.get('expected','-')} |\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
