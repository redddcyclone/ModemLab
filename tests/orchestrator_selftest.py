"""Process-level tests without SIP or serial hardware."""

import io
import json
import os
import signal
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from orchestrator import READY, supervise

SIZE = 4096


def fixture(role, scenario, server):
    directory = Path(
        os.environ["MODEMLAB_ARTIFACT_DIR"]
    )

    stopped = False

    def interrupt(signum, frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, interrupt)

    if role == "server":
        if scenario == "startup_failure":
            return 1

        if scenario != "startup_timeout":
            print(READY[server], flush=True)

        deadline = time.monotonic() + 8

        while (
            not stopped
            and time.monotonic() < deadline
        ):
            if (
                server != "dmodem"
                and scenario != "startup_timeout"
                and list(
                    (directory.parent / "client")
                    .glob("*.tgz")
                )
            ):
                break

            time.sleep(0.02)

        if scenario == "missing_bundle":
            return 0

        result = {
            "connected": (
                not stopped or server == "dmodem"
            ),
            "interrupted": stopped,
            "success": not stopped,
            "rx_bytes": SIZE,
            "tx_bytes": SIZE - (
                scenario == "mismatch"
            ),
            "capture": {
                "status": "failed",
                "success": False,
            },
        }

        status = int(stopped)

    else:
        assert (
            directory.parent / "server-console.log"
        ).is_file()

        ok = scenario != "client_failure"

        result = {
            "success": ok,
            "hangup_confirmed": ok,
            "roundtrip": {
                "success": ok,
                "hash_match": ok,
                "verified_bytes": SIZE if ok else 0,
            },
        }

        status = int(not ok)

    data = json.dumps(result).encode()

    with tarfile.open(
        directory / "fixture.tgz", "w:gz"
    ) as archive:
        member = tarfile.TarInfo(
            "fixture/result.json"
        )

        member.size = len(data)

        archive.addfile(
            member, io.BytesIO(data)
        )

    return status


def tests(directory):
    results = []

    scenarios = (
        ("normal", "v90modem", True),
        ("normal", "libv90modem", True),
        ("normal", "binmodem", True),
        ("mismatch", "binmodem", False),
        ("controlled_stop", "dmodem", True),
        ("startup_failure", "v90modem", False),
        ("startup_timeout", "v90modem", False),
        ("client_failure", "v90modem", False),
        ("missing_bundle", "v90modem", False),
        ("mismatch", "libv90modem", False),
    )

    for scenario, server, expected in scenarios:
        name = server + "_" + scenario

        case = directory / name
        case.mkdir()

        def command(role):
            return [
                sys.executable,
                str(Path(__file__).resolve()),
                "--fixture",
                role,
                scenario,
                server,
            ]

        try:
            result = supervise(
                case,
                server,
                SIZE,
                command("server"),
                command("client"),
                0.5 if scenario == "startup_timeout"
                else 3,
                5,
                show=False,
            )

            (case / "result.json").write_text(
                json.dumps(result, indent=2) + "\n"
            )

            assert (
                result["success"] is expected
            ), result

            if scenario.startswith("startup_"):
                assert not result["server_ready"]
                assert "client" not in result

            if scenario == "controlled_stop":
                assert result["controlled_server_stop"]

            if expected:
                assert (
                    result["capture"]["status"] == "failed"
                )

            if scenario == "missing_bundle":
                assert (
                    "bundle_error" in result["server"]
                )

            if scenario == "mismatch":
                assert not result["server_byte_match"]

            results.append({
                "test": name,
                "passed": True,
            })

            print(f"[PASS] {name}", flush=True)

        except Exception as exc:
            results.append({
                "test": name,
                "passed": False,
                "error": str(exc),
            })

            print(
                f"[FAIL] {name}: {exc}",
                flush=True,
            )

    passed = sum(
        entry["passed"]
        for entry in results
    )

    summary = {
        "passed": passed,
        "total": len(results),
        "success": passed == len(results),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n"
    )

    print(
        f"\nPassed: {passed}/{len(results)}",
        flush=True,
    )

    return summary["success"]


def main():
    directory = new_bundle(
        load_config(), "orchestrator-selftest"
    )

    success = tests(directory)

    archived = archive_bundle(directory)

    return 0 if success and archived == 0 else 1


if __name__ == "__main__":
    sys.exit(
        fixture(*sys.argv[2:])
        if len(sys.argv) > 1
        and sys.argv[1] == "--fixture"
        else main()
    )
