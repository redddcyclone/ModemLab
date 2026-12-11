# SPDX-License-Identifier: MIT
"""Native BinModem PPP and network stack qualification."""

import argparse
from qualification import require, run_logged, install_cancel_handler
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from configuration import ROOT, load_config, project_path
from lab_cli import new_bundle, archive_bundle


PROFILES = {
    "ppp": ("-p", "ppp", "--lib", "--tests"),
    "proxy": ("-p", "proxy", "--lib", "--tests"),
    "calls": ("-p", "modem", "--test", "ppp_call", "--test", "web_call"),
    "login": ("-p", "login", "--lib", "--tests"),
    "ras": ("-p", "modem", "--test", "dialin_call"),
}

EXPECTED_COUNTS = {"ppp": 140, "proxy": 29, "calls": 6, "login": 19, "ras": 3}

REQUIRED_CALLS = {
    "a_ping_crosses_a_call",
    "a_ping_crosses_a_slow_call",
    "two_ends_on_one_cable_can_ping_each_other",
    "a_ppp_link_survives_a_v34_retrain",
    "a_page_comes_back_over_a_call",
    "a_page_comes_back_over_a_v34_call",
}


REQUIRED_RAS = {
    "a_caller_logs_in_at_the_prompt_types_ppp_and_pings",
    "a_caller_that_goes_straight_to_ppp_is_asked_with_chap",
    "a_caller_with_the_wrong_password_gets_no_link",
}
REQUIRED_AUTH = {
    "the_right_account_gets_in_over_chap",
    "an_account_without_a_password_is_let_in_over_pap",
    "a_wrong_password_is_refused_and_the_link_ends_with_the_reason",
    "a_caller_that_stays_silent_is_not_let_through",
    "a_caller_with_no_account_is_told_no_rather_than_hanging",
}
REQUIRED = {"calls": REQUIRED_CALLS, "ras": REQUIRED_RAS, "ppp": REQUIRED_AUTH}


def inspect(output, expected=None):
    summaries = re.findall(
        r"test result: (ok|FAILED)\. "
        r"(\d+) passed; (\d+) failed; (\d+) ignored;",
        output,
    )

    passed = sum(int(row[1]) for row in summaries)
    failed = sum(int(row[2]) for row in summaries)
    ignored = sum(int(row[3]) for row in summaries)

    rows = re.findall(r"^test (\S+) \.\.\. (ok|FAILED|ignored)(?:,.*)?\s*$", output, re.M)
    names = {name for name, state in rows if state == "ok"}
    failed_names = {name for name, state in rows if state == "FAILED"}
    ignored_names = {name for name, state in rows if state == "ignored"}
    # Count per-test lines as well as summaries: a build failure, abort,
    # skipped executable or duplicated result cannot masquerade as coverage.
    complete = bool(summaries and len(rows) == passed + failed + ignored
                    and len({name for name, state in rows}) == len(rows)
                    and len(names) == passed and len(failed_names) == failed
                    and len(ignored_names) == ignored
                    and all((row[0] == "ok") == (int(row[2]) == 0) for row in summaries)
                    and (expected is None or len(rows) == expected))

    return {
        "passed": passed,
        "failed": failed,
        "ignored": ignored,
        "passed_names": sorted(names),
        "failed_names": sorted(failed_names),
        "ignored_names": sorted(ignored_names),
        "complete": complete,
        "success": bool(
            complete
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
        inspect(good, 1)["complete"],
        not inspect(good.replace("test sample ... ok\n", ""), 1)["complete"],
        not inspect(good + "\n" + good, 2)["complete"],
        inspect(good.replace("... ok", "... FAILED").replace("ok. 1 passed; 0 failed", "FAILED. 0 passed; 1 failed"), 1)["complete"],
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

    parser.add_argument("--timeout", type=int, default=1800,
                        help="Maximum seconds per native command")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    if args.profile == "selftest":
        return 0 if selftest() else 1

    install_cancel_handler()
    config = load_config()
    directory = new_bundle(config, "network").resolve()

    report = {
        "kind": "native-network-qualification",
        "profile": args.profile,
        "profiles": {},
        "success": False,
    }

    try:
        require(selftest(), "Network parser selftest failed")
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

                rc = run_logged(command, logfile, repository, env, args.timeout)

                entry = inspect(logfile.read_text(), EXPECTED_COUNTS[profile])
                entry["expected"] = EXPECTED_COUNTS[profile]
                entry["returncode"] = rc
                entry["success"] = entry["success"] and rc == 0

                required = REQUIRED.get(profile, set())
                completed = set(entry["passed_names"]) | set(entry["failed_names"])
                entry["missing_required_tests"] = sorted(required - completed)
                entry["failed_required_tests"] = sorted(required - set(entry["passed_names"]))
                if profile == "calls":
                    entry["missing_required_calls"] = entry["failed_required_tests"]
                entry["success"] = entry["success"] and not entry["failed_required_tests"]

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

    except KeyboardInterrupt:
        report["interrupted"] = True
    except Exception as exc:
        report["error"] = str(exc) or repr(exc)

    finally:
        (directory / "network-result.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        print(json.dumps(report, indent=2), flush=True)

    archived = archive_bundle(directory)
    return 0 if archived == 0 and report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
