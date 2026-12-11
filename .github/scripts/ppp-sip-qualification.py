"""Separate strict PPP call outcomes from incomplete infrastructure."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
PIN = "147ca40cab6ace0f09f6ce5868423a54fc8b486c"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--http-only", action="store_true")
    args = parser.parse_args()
    root = ROOT / ("artifacts/ppp-http-qualification" if args.http_only else "artifacts/ppp-sip-qualification")
    root.mkdir(parents=True, exist_ok=False)
    subprocess.run([str(ROOT / "lab"), "network", "sip", "selftest"], check=True, cwd=ROOT)
    rows = []
    profiles = ("http",) if args.http_only else ("chap", "pap", "reject", "terminal")
    for mode, profile in [(m, p) for m in ("v34", "v22bis") for p in profiles]:
        name = f"{mode}-{profile}"
        directory = root / name
        directory.mkdir()
        try:
            with (directory / "console.log").open("wb") as log:
                rc = subprocess.run([str(ROOT / "lab"), "network", "sip", profile, "--mode", mode,
                                     "--timeout", "180" if profile == "http" else "120"],
                                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                    env=dict(os.environ, MODEMLAB_ARTIFACT_DIR=str(directory))).returncode
            archives = list(directory.glob("ppp-sip-*.tgz"))
            if len(archives) != 1:
                raise RuntimeError("Missing archived call")
            with tarfile.open(archives[0], "r:gz") as archive:
                prefix = archives[0].name[:-4]
                result = json.load(archive.extractfile(prefix + "/result.json"))
                for role in ("caller", "server"):
                    for suffix in (".log", ".json"):
                        if not archive.extractfile(prefix + "/" + role + suffix).read():
                            raise RuntimeError("Missing endpoint evidence")
                if rc == 0 and profile == "http":
                    body = archive.extractfile(prefix + "/http-body.bin").read()
                    expected = bytes((n * 37 + n // 13) % 256 for n in range(2048))
                    if not (body == expected and result.get("network_isolated") is True
                            and result.get("http") == {"status": 200, "bytes": len(expected),
                                "sha256": hashlib.sha256(expected).hexdigest(),
                                "origin_requests": ["/modemlab-ppp-test"], "verified": True}):
                        raise RuntimeError("Incomplete HTTP body or origin evidence")
            capture = result.get("capture", {})
            peers = result.get("endpoints", {})
            if not (result.get("mode") == mode and result.get("profile") == profile
                    and result.get("server_ready") and not result.get("error") and not result.get("forced")
                    and result.get("before") == result.get("after")
                    and result["before"]["revision"] == PIN and set(peers) == {"caller", "server"}
                    and capture.get("success") and capture.get("packets", 0) > 0
                    and capture.get("truncated_packets") == 0 and capture.get("tcpdump_kernel_dropped") == 0
                    and rc in (0, 1) and result.get("success") == (rc == 0)):
                raise RuntimeError("Incomplete call evidence")
            if rc == 0 and not all(v["ppp"]["verified"] for v in peers.values()):
                raise RuntimeError("Missing PPP proof")
            row = {"status": "PASS" if rc == 0 else "QUALIFICATION_FAILED",
                   "http": result.get("http"),
                   "endpoints": {k: v["ppp"] for k, v in peers.items()},
                   "connect": {k: v["native"].get("connect") for k, v in peers.items()}}
        except Exception as exc:
            row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
        row["case"] = name
        rows.append(row)
        print(json.dumps(row), flush=True)
        (root / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(any(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
