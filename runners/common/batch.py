"""Consolidate command logs and artifacts into one verified bundle."""

import argparse
import json
import os
import re
import signal
import subprocess
import sys

from configuration import ROOT, load_config
from qualification import install_cancel_handler
from lab_cli import new_bundle, archive_bundle


def checkpoint():
    lab = str(ROOT / "lab")

    commands = [
        [lab, "selftest", "host"],
        [lab, "selftest", "deps"],
        [lab, "selftest", "asterisk"],
        [lab, "selftest", "windows-setup"],
        [lab, "selftest", "software"],
        [lab, "selftest", "maintenance"],
        [lab, "selftest", "bridge"],
        [lab, "protocol", "selftest"],
        [lab, "line", "selftest"],
        [lab, "network", "selftest"],
        [lab, "deps", "check", "all"],
    ]

    commands.extend([
        [lab, "selftest", name]
        for name in (
            "roundtrip",
            "pcap",
            "serial",
            "windows-map",
            "error-control",
            "profiles",
            "client",
            "diagnostics",
            "online-diagnostics",
            "orchestrator",
            "repetition",
            "binmodem-echo",
        )
    ])

    for server in (
        "v90modem", "dmodem",
        "binmodem", "libv90modem",
    ):
        policies = (
            ("lapm",)
            if server == "libv90modem"
            else ("raw", "lapm")
        )

        for policy in policies:
            command = [
                lab, "server", server,
                "v90", "--smoke",
                "--error-control", policy,
            ]

            if server == "binmodem":
                command.append("--echo")

            commands.append(command)

    return commands


def requires_bundle(command):
    """Text-only checks are preserved in console.log."""

    lab = str(ROOT / "lab")

    console_only = (
        [lab, "selftest", "host"],
        [lab, "selftest", "deps"],
        [lab, "selftest", "asterisk"],
        [lab, "selftest", "windows-setup"],
        [lab, "selftest", "software"],
        [lab, "selftest", "maintenance"],
        [lab, "selftest", "bridge"],
        [lab, "protocol", "selftest"],
        [lab, "line", "selftest"],
        [lab, "network", "selftest"],
        [lab, "deps", "check", "all"],
    )

    return command not in console_only


def run_one(command, directory):
    directory.mkdir()

    env = dict(
        os.environ,
        MODEMLAB_ARTIFACT_DIR=str(directory),
        PYTHONUNBUFFERED="1",
    )

    with (directory / "console.log").open("wb") as log:

        def emit(data):
            log.write(data)
            log.flush()

            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()

        with subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as child:

            try:
                for data in iter(
                    lambda: child.stdout.read1(65536),
                    b"",
                ):
                    emit(data)

                return child.wait()

            except KeyboardInterrupt:
                for sig, timeout in (
                    (signal.SIGINT, 90),
                    (signal.SIGTERM, 10),
                    (signal.SIGKILL, 10),
                ):
                    try:
                        os.killpg(child.pid, sig)
                    except ProcessLookupError:
                        pass

                    try:
                        output, _ = child.communicate(
                            timeout=timeout
                        )

                        emit(output or b"")
                        break

                    except subprocess.TimeoutExpired:
                        continue

                raise


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--name",
        default="batch",
    )

    parser.add_argument(
        "--suite",
        action="store_true",
    )

    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
    )

    args = parser.parse_args()
    install_cancel_handler()

    command = args.command

    if command and command[0] == "--":
        command = command[1:]

    if args.suite == bool(command):
        parser.error(
            "Specify either --suite or -- COMMAND [ARGS]"
        )

    if not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}",
        args.name,
    ):
        parser.error("Invalid bundle name")

    commands = (
        checkpoint()
        if args.suite
        else [command]
    )

    directory = new_bundle(
        load_config(),
        args.name,
    ).resolve()

    report = {
        "success": False,
        "commands": [],
        "total": len(commands),
    }

    try:
        for index, cmd in enumerate(commands, 1):
            entry = {
                "command": cmd,
                "returncode": None,
            }

            report["commands"].append(entry)

            sub = directory / f"{index:02d}"

            print(
                f"\n===== BATCH {index}/{len(commands)} =====",
                flush=True,
            )

            try:
                entry["returncode"] = run_one(
                    cmd, sub
                )

            except OSError as exc:
                entry["error"] = str(exc)

            entry["bundles"] = sorted(
                path.name
                for path in sub.glob("*.tgz")
            )

            entry["success"] = (
                entry["returncode"] == 0
                and (
                    not args.suite
                    or not requires_bundle(cmd)
                    or bool(entry["bundles"])
                )
            )

            print(
                "[OK]" if entry["success"] else "[FAIL]",
                flush=True,
            )

        report["success"] = all(
            entry["success"]
            for entry in report["commands"]
        )

    except KeyboardInterrupt:
        report["interrupted"] = True

        print(
            "[WARNING] Batch interrupted",
            flush=True,
        )

    finally:
        report["passed"] = sum(
            bool(entry.get("success"))
            for entry in report["commands"]
        )

        (directory / "result.json").write_text(
            json.dumps(report, indent=2) + "\n",
            encoding="utf-8",
        )

        print(
            f"\nPassed: {report['passed']}/{report['total']}",
            flush=True,
        )

        archived = archive_bundle(directory)

    return (
        0
        if report["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
