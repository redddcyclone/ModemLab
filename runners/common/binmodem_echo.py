"""Build and validate the external BinModem echo adapter."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from configuration import ROOT, load_config, project_path
from lab_cli import new_bundle, archive_bundle

SOURCE = ROOT / "runners/bridges/binmodem_echo.rs"
FAX_SOURCE = ROOT / "runners/bridges/fax_document.rs"
PPP_DTE_SOURCE = ROOT / "runners/bridges/ppp_dte.rs"
BUILD = ROOT / "build/binmodem-echo"
MANIFEST = BUILD / "Cargo.toml"
STAMP = BUILD / "build-info.json"

BINARY = (
    BUILD / "target/release/modemlab-binmodem-echo"
)

NAME = "modemlab-binmodem-echo"

TESTS = (
    "v21_binary_echo",
    "v32_binary_echo",
    "v32_raw_echo",
    "v32_lapm_echo",
    "v34_raw_echo",
)


def digest(path):
    value = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            value.update(chunk)

    return value.hexdigest()


def repository(config):
    return project_path(
        config["servers"]["binmodem"]["repository"]
    )


def source_identity(repo):
    revision = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        text=True,
    ).strip()

    dirty = subprocess.check_output(
        [
            "git", "-C", str(repo),
            "status", "--porcelain",
            "--untracked-files=no",
        ],
        text=True,
    ).strip()

    if dirty:
        raise RuntimeError(
            "BinModem upstream has tracked modifications"
        )

    return {
        "revision": revision,
        "adapter_sha256": digest(SOURCE),
        "fax_adapter_sha256": digest(FAX_SOURCE),
        "ppp_dte_adapter_sha256": digest(PPP_DTE_SOURCE),
        "upstream_lock_sha256": digest(
            repo / "Cargo.lock"
        ),
    }


def build(config):
    repo = repository(config)

    identity = source_identity(repo)

    BUILD.mkdir(
        parents=True,
        exist_ok=True,
    )

    source_dir = BUILD / "src"

    source_dir.mkdir(exist_ok=True)

    if STAMP.exists():
        STAMP.unlink()

    shutil.copy2(
        SOURCE,
        source_dir / "main.rs",
    )

    shutil.copy2(FAX_SOURCE, source_dir / "fax_document.rs")
    shutil.copy2(PPP_DTE_SOURCE, source_dir / "ppp_dte.rs")

    shutil.copy2(
        repo / "Cargo.lock",
        BUILD / "Cargo.lock",
    )

    lines = [
        "[package]",
        f'name = "{NAME}"',
        'version = "0.1.0"',
        'edition = "2024"',
        'license = "GPL-3.0-or-later"',
        "",
        "[workspace]",
        "",
        "[dependencies]",
    ]

    for crate in ("modem", "sip", "line", "ppp", "login", "proxy", "fax"):
        dependency = repo / "crates" / crate

        if not (
            dependency / "Cargo.toml"
        ).is_file():
            raise RuntimeError(
                f"Missing upstream crate: {crate}"
            )

        path = json.dumps(
            str(dependency),
            ensure_ascii=False,
        )

        lines.append(
            f"{crate} = {{ path = {path} }}"
        )

    lines.extend([
        "",
        "[profile.release]",
        "opt-level = 3",
        'lto = "thin"',
        "strip = true",
        "",
    ])

    MANIFEST.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    command = [
        "cargo",
        "build",
        "--release",
        "--offline",
        "--manifest-path", str(MANIFEST),
        "--target-dir", str(BUILD / "target"),
    ]

    jobs = os.environ.get("MODEMLAB_JOBS")

    if jobs:
        if int(jobs) <= 0:
            raise ValueError("Invalid MODEMLAB_JOBS")

        command.extend([
            "--jobs", str(int(jobs))
        ])

    print(
        f"BinModem revision: {identity['revision']}",
        flush=True,
    )

    print(
        "Building external binary echo adapter",
        flush=True,
    )

    subprocess.run(
        command,
        cwd=BUILD,
        check=True,
    )

    if source_identity(repo) != identity:
        raise RuntimeError(
            "Upstream or adapter changed during compilation"
        )

    if not BINARY.is_file():
        raise RuntimeError(
            "Compiled echo adapter is missing"
        )

    identity["binary_sha256"] = digest(BINARY)

    STAMP.write_text(
        json.dumps(identity, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"[OK] Echo adapter built: {BINARY}",
        flush=True,
    )


def binary_for(repo):
    if (
        not BINARY.is_file()
        or not os.access(BINARY, os.X_OK)
        or not STAMP.is_file()
    ):
        raise RuntimeError(
            "BinModem echo adapter unavailable; "
            "run ./lab build binmodem-echo"
        )

    actual = source_identity(repo)

    actual["binary_sha256"] = digest(BINARY)

    saved = json.loads(
        STAMP.read_text(encoding="utf-8")
    )

    if actual != saved:
        raise RuntimeError(
            "Stale or modified BinModem echo adapter; "
            "run ./lab build binmodem-echo"
        )

    return BINARY


def read_native(path, *, ppp=False):
    data = json.loads(
        path.read_text(encoding="utf-8")
    )

    if not isinstance(data, dict):
        raise ValueError(
            "Invalid native echo result"
        )

    for key in (
        "ready", "connected", "success"
    ):
        if type(data.get(key)) is not bool:
            raise ValueError(
                f"Invalid native echo field: {key}"
            )

    for key in ("rx_bytes", "tx_bytes"):
        if (
            type(data.get(key)) is not int
            or data[key] < 0
        ):
            raise ValueError(
                f"Invalid native echo counter: {key}"
            )

    if not data["ready"]:
        raise ValueError(
            "Native echo readiness not confirmed"
        )

    if not ppp and data["tx_bytes"] > data["rx_bytes"]:
        raise ValueError(
            "Invalid native echo byte counts"
        )

    if data.get("termination") not in (
        "call_ended",
        "runtime_timeout",
        "hold_timeout",
        "echo_error",
    ):
        raise ValueError(
            "Invalid native echo termination"
        )

    expected_success = (
        data["connected"]
        and data["termination"] == "call_ended"
        and (ppp or data["rx_bytes"] == data["tx_bytes"])
    )

    if (not ppp and data["success"] != expected_success) or (ppp and data["success"] and not expected_success):
        raise ValueError(
            "Inconsistent native echo result"
        )

    return data


def selftest(config):
    directory = new_bundle(
        config, "binmodem-echo-selftest"
    )

    summary = {
        "success": False,
        "passed": 0,
        "total": len(TESTS),
        "tests": [],
    }

    try:
        binary = binary_for(
            repository(config)
        )

        proc = subprocess.run(
            [str(binary), "--selftest"],
            cwd=directory,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=300,
        )

        output = proc.stdout

        (directory / "native-selftest.log").write_text(
            output,
            encoding="utf-8",
        )

        print(output, end="", flush=True)

        lines = output.splitlines()

        for name in TESTS:
            passed = (
                lines.count(f"[PASS] {name}") == 1
            )

            summary["tests"].append({
                "test": name,
                "passed": passed,
            })

        summary["passed"] = sum(
            entry["passed"]
            for entry in summary["tests"]
        )

        summary["returncode"] = proc.returncode

        summary["success"] = (
            proc.returncode == 0
            and summary["passed"] == len(TESTS)
        )

    except subprocess.TimeoutExpired as exc:
        output = exc.output or b""

        if isinstance(output, bytes):
            output = output.decode(
                "utf-8", errors="replace"
            )

        (directory / "native-selftest.log").write_text(
            output,
            encoding="utf-8",
        )

        summary["error"] = (
            "Native binary self-test timeout"
        )

    except Exception as exc:
        summary["error"] = str(exc)

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {summary['passed']}/{summary['total']}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0
        if summary["success"] and archived == 0
        else 1
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "command",
        choices=("build", "selftest"),
    )

    args = parser.parse_args()

    try:
        config = load_config()

        if args.command == "build":
            build(config)
            return 0

        return selftest(config)

    except Exception as exc:
        print(f"[ERROR] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
