"""Fail-closed source release gate; no modem result is changed by publication."""
import json
import os
from pathlib import Path
import re
import subprocess

REQUIRED = [
    "BinModem explicit link qualification",
    "BinModem fax qualification",
    "Fax voice and supplementary services",
    "Infrastructure checks",
    "Library link qualification",
    "Link and recovery qualification",
    "Mixed native fax over SIP",
    "Native BBS and ZMODEM over SIP",
    "Native PPP stack over digital clear channel",
    "Native V.80 synchronous access over SIP",
    "Native analyzer qualification",
    "Native circuit and synchronous access qualification",
    "Native clear channel framing over SIP",
    "Native external interfaces",
    "Native frontend build and CLI qualification",
    "Native library API qualification",
    "Native library option qualification",
    "Native replay qualification",
    "Native x2 host staging qualification",
    "PPP and dial-in qualification",
    "Upstream baseline",
    "v2 final route census"
]
ROOT = Path(__file__).resolve().parents[2]

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

def main():
    require(os.environ.get("GITHUB_REF") == "refs/heads/main", "Not main")
    manifest = json.loads((ROOT / ".github/release/v2.0.0.json").read_text())
    require(manifest.get("version") == "2.0.0" and manifest.get("reviewed") is True,
            "No explicit reviewed release authorization")
    candidate = manifest.get("candidate", "")
    require(re.fullmatch(r"[0-9a-f]{40}", candidate) is not None, "Invalid candidate SHA")
    head = git("rev-parse", "HEAD")
    require(head == os.environ["GITHUB_SHA"], "Checkout mismatch")
    git("merge-base", "--is-ancestor", candidate, head)
    # Only release metadata/docs may change after the reviewed candidate.
    for path in git("diff", "--name-only", candidate, head).splitlines():
        require(path.startswith("docs/") or path in {
            "README.md", "CHANGELOG.md", ".github/release/v2.0.0.json",
            ".github/workflows/publish-v2.yml", ".github/scripts/publish-v2.py"
        }, "Unreviewed code change: " + path)
    require('VERSION="2.0.0"' in (ROOT / "lab").read_text(), "Version mismatch")
    notes = ROOT / "docs/history/v2.0.0-release.md"
    require(notes.is_file() and notes.stat().st_size > 0, "Missing reviewed release notes")
    runs = manifest.get("runs", {})
    require(set(runs) == set(REQUIRED), "Missing or unexpected qualification campaign")
    require(len({row["id"] for row in runs.values()}) == len(REQUIRED), "Duplicate runs")
    repo = os.environ["GITHUB_REPOSITORY"]
    for name in REQUIRED:
        row = runs[name]
        run_id, sha = row["id"], row["sha"]
        require(type(run_id) is int and run_id > 0 and re.fullmatch(r"[0-9a-f]{40}", sha),
                "Invalid run record: " + name)
        run = json.loads(subprocess.check_output(
            ["gh", "api", f"repos/{repo}/actions/runs/{run_id}"], text=True))
        require(run["name"] == name and run["head_sha"] == sha
                and run["status"] == "completed" and run["conclusion"] == "success",
                "Qualification not successful: " + name)
        git("merge-base", "--is-ancestor", sha, candidate)
        if name in ("v2 final route census", "Infrastructure checks", "Upstream baseline"):
            require(sha == candidate, "Core release check is not at candidate: " + name)
        print(f"Verified {name}: {run_id} ({sha})")
    print("Reviewed release gate passed")

if __name__ == "__main__":
    main()
