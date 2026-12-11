# SPDX-License-Identifier: MIT
"""Receipts for builds invoked by lab; not clean-build attestations."""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from configuration import ROOT

PROJECTS = {
    "dmodem": ("D-Modem", "build/dmodemd/dmodemd"),
    "binmodem": ("BinModem", "target/release/modem-sip"),
    "libv90modem": ("libv90modem", "build/libv90modem.a"),
    "v90modem": ("v90modem", "sip_v90_modem"),
}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args],
                                   text=True, timeout=30).strip()


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def snapshot(name, root=ROOT):
    repo, binary = PROJECTS[name]
    path = root / repo
    if not (path / ".git").exists():
        raise RuntimeError(f"Missing submodule: {repo}")
    return {
        "revision": git(path, "rev-parse", "HEAD"),
        "pin": git(root, "rev-parse", "HEAD:" + repo),
        "tracked_changes": git(path, "status", "--porcelain", "--untracked-files=no"),
        "binary_sha256": digest(path / binary) if (path / binary).is_file() else None,
    }


def clean_pin(state):
    return not state["tracked_changes"] and state["revision"] == state["pin"]


def receipt_status(state, receipt):
    if not state["binary_sha256"]:
        return "missing_binary"
    if not clean_pin(state):
        return "source_mismatch"
    if receipt is None:
        return "unrecorded"
    return "recorded_build" if receipt.get("state") == state else "stale_receipt"


def inspect(name, root=ROOT):
    try:
        state = snapshot(name, root)
        path = root / "build/receipts" / (name + ".json")
        receipt = json.loads(path.read_text()) if path.is_file() else None
        if receipt is not None and not isinstance(receipt, dict):
            raise ValueError("Invalid build receipt")
        return {"status": receipt_status(state, receipt), "state": state, "receipt": receipt}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        return {"status": "unavailable", "error": str(exc)}


def build(target, root=ROOT):
    selected = list(PROJECTS) if target == "all" else [target]
    before = {name: snapshot(name, root) for name in selected}
    if not all(clean_pin(state) for state in before.values()):
        raise RuntimeError("Build receipts require clean tracked sources at pinned revisions")
    directory = root / "build/receipts"
    directory.mkdir(parents=True, exist_ok=True)
    for name in selected:
        (directory / (name + ".json")).unlink(missing_ok=True)
    command = ["bash", str(root / "runners/build"), target]
    rc = subprocess.run(command, cwd=root).returncode
    if rc:
        return rc
    after = {name: snapshot(name, root) for name in selected}
    for name, state in after.items():
        if not clean_pin(state) or not state["binary_sha256"] or any(
            state[key] != before[name][key] for key in ("pin", "revision", "tracked_changes")
        ):
            raise RuntimeError(f"Build identity changed: {name}")
    for name, state in after.items():
        path = directory / (name + ".json")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"state": state, "recorded_at": datetime.now(timezone.utc).isoformat(),
                                  "scope": "successful_local_build_invocation_not_clean_build_attestation"}, indent=2) + "\n")
        tmp.replace(path)
        print("[OK] Build receipt:", path)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "status"))
    parser.add_argument("target", nargs="?", choices=(*PROJECTS, "all"), default="all")
    args = parser.parse_args()
    try:
        if args.action == "build":
            return build(args.target)
        selected = PROJECTS if args.target == "all" else (args.target,)
        print(json.dumps({name: inspect(name) for name in selected}, indent=2))
        return 0
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print("[ERROR]", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
