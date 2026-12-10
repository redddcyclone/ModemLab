# SPDX-License-Identifier: MIT
"""Native BinModem PPP and network stack qualification."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from configuration import ROOT, load_config, project_path


PROFILES = {
    "ppp": ("-p", "ppp", "--lib", "--tests"),
    "proxy": ("-p", "proxy", "--lib", "--tests"),
    "calls": ("-p", "modem", "--test", "ppp_call", "--test", "web_call"),
}

EXPECTED_COUNTS = {"ppp": 140, "proxy": 29, "calls": 6}

REQUIRED_CALLS = {
    "a_ping_crosses_a_call",
    "a_ping_crosses_a_slow_call",
    "two_ends_on_one_cable_can_ping_each_other",
    "a_ppp_link_survives_a_v34_retrain",
    "a_page_comes_back_over_a_call",
    "a_page_comes_back_over_a_v34_call",
}


def inspect(output, expected=None):
    summaries = re.findall(
        r"test result: (ok|FAILED)\. "
        r"(\d+) passed; (\d+) failed; (\d+) ignored;",
        output,
    )

    passed = sum(int(row[1]) for row in summaries)
    failed = sum(int(row[2]) for row in summaries)
    ignored = sum(int(row[3]) for row in summaries)

    names = set(re.findall(
        r"^test (\S+) \.\.\. ok\s*$",
        output, re.MULTILINE,
    ))

    return {
        "passed": passed,
        "failed": failed,
        "ignored": ignored,
        "passed_names": sorted(names),
        "success": bool(
            summaries
            and passed > 0
            and failed == 0
            and ignored == 0
            and (expected is None or passed == expected)
            and all(row[0] == "ok" for row in summaries)
        ),
    }


def selftest():
    good = (
        "test sample ... ok\n"
        "test result: ok. 1 passed; 0 failed; 0 ignored;"
    )

    checks = [
        inspect(good)["success"],
        inspect(good, 1)["success"],
        not inspect(good, 2)["success"],
        inspect(good)["passed_names"] == ["sample"],
        not inspect("")["success"],
        not inspect(good.replace("1 passed", "0 passed"))["success"],
        not inspect(good.replace("0 failed", "1 failed"))["success"],
        not inspect(good.replace("0 ignored", "1 ignored"))["success"],
        not inspect(good.replace("result: ok", "result: FAILED"))["success"],
    ]

    print(f"Passed: {sum(checks)}/{len(checks)}")
    return all(checks)


def snapshot(repository):
    revision = subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        text=True,
    ).strip()

    modified = subprocess.check_output([
        "git", "-C", str(repository), "status",
        "--porcelain", "--untracked-files=no",
    ], text=True).strip()

    if modified:
        raise RuntimeError("BinModem tracked sources modified")

    binaries = {}

    for name in ("modem-sip", "modem-pty"):
        path = repository / "target/release" / name

        binaries[name] = (
            hashlib.sha256(path.read_bytes()).hexdigest()
            if path.is_file() else None
        )

    return {
        "revision": revision,
        "production": binaries,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "profile", nargs="?", default="all",
        choices=(*PROFILES, "all", "selftest"),
    )

    args = parser.parse_args()

    if args.profile == "selftest":
        return 0 if selftest() else 1

    directory = Path(os.environ["MODEMLAB_ARTIFACT_DIR"])
    directory.mkdir(parents=True, exist_ok=True)

    report = {
        "kind": "native-network-qualification",
        "profiles": {},
        "success": False,
    }

    try:
        assert selftest()

        config = load_config()
        repository = project_path(
            config["servers"]["binmodem"]["repository"]
        )

        report["before"] = snapshot(repository)

        cargo = shutil.which("cargo")
        if not cargo:
            fallback = Path.home() / ".cargo/bin/cargo"
            if fallback.is_file():
                cargo = str(fallback)

        if not cargo:
            raise RuntimeError("Cargo is not installed; no installation attempted")

        report["cargo"] = subprocess.check_output(
            [cargo, "--version"], text=True
        ).strip()

        selected = (
            tuple(PROFILES) if args.profile == "all"
            else (args.profile,)
        )

        with tempfile.TemporaryDirectory(
            prefix="modemlab-network-", dir="/tmp"
        ) as tmp:

            env = dict(
                os.environ,
                CARGO_TARGET_DIR=tmp,
                CARGO_TERM_COLOR="never",
            )

            for profile in selected:
                command = [
                    cargo, "test",
                    "--release", "--locked", "--offline", "--no-fail-fast",
                    *PROFILES[profile],
                    "--", "--test-threads=1",
                ]

                print("\n$", " ".join(command), flush=True)

                logfile = directory / (profile + ".log")

                with logfile.open("w") as log:
                    with subprocess.Popen(
                        command,
                        cwd=repository,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        errors="replace",
                    ) as process:

                        for line in process.stdout:
                            print(line, end="", flush=True)
                            log.write(line)

                        rc = process.wait()

                entry = inspect(logfile.read_text(), EXPECTED_COUNTS[profile])
                entry["expected"] = EXPECTED_COUNTS[profile]
                entry["returncode"] = rc
                entry["success"] = entry["success"] and rc == 0

                if profile == "calls":
                    missing = sorted(
                        REQUIRED_CALLS - set(entry["passed_names"])
                    )
                    entry["missing_required_calls"] = missing
                    entry["success"] = entry["success"] and not missing

                report["profiles"][profile] = entry

        report["after"] = snapshot(repository)

        report["success"] = bool(
            report["after"] == report["before"]
            and set(report["profiles"]) == set(selected)
            and all(
                entry["success"]
                for entry in report["profiles"].values()
            )
        )

    except Exception as exc:
        report["error"] = str(exc) or repr(exc)

    finally:
        (directory / "network-result.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        print(json.dumps(report, indent=2), flush=True)

    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
