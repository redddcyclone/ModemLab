"""Process-level tests without SIP or serial hardware."""

import io
import json
import os
import signal
import sys
import tarfile
import time
from pathlib import Path
from unittest.mock import patch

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
    aborted = False

    def abort(signum, frame):
        nonlocal aborted
        aborted = True

    signal.signal(signal.SIGUSR1, abort)

    def interrupt(signum, frame):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, interrupt)

    if role == "server":
        if scenario == "startup_failure":
            return 1

        if scenario != "startup_timeout":
            print(READY[server], flush=True)

        if scenario in ("server_failure", "server_abort"):
            deadline = time.monotonic() + 3

            # Synchronization markers belong in the case
            # directory, never in a child bundle directory.
            while not (
                directory.parent / "client-started"
            ).exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "Client fixture did not start"
                    )

                time.sleep(0.02)

            stopped = True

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

        if scenario == "client_failure":
            deadline = time.monotonic() + 0.7

            while time.monotonic() < deadline:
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

        if scenario in ("server_failure", "server_abort"):
            (
                directory.parent / "client-started"
            ).touch()

            deadline = time.monotonic() + 3

            while not (
                directory.parent / "server/fixture.tgz"
            ).exists():
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "Server fixture did not finish"
                    )

                time.sleep(0.02)

            if scenario == "server_abort":
                deadline = time.monotonic() + 6
                while not aborted:
                    if stopped or time.monotonic() >= deadline:
                        return 1
                    time.sleep(0.02)
            else:
                deadline = time.monotonic() + 0.7
                while time.monotonic() < deadline:
                    time.sleep(0.02)
                if stopped:
                    return 1

        ok = scenario not in (
            "client_failure", "server_failure", "server_abort"
        )

        result = {
            "success": ok,
            "hangup_confirmed": ok,
            "server_abort_requested": aborted,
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
        ("server_failure", "v90modem", False),
        ("server_abort", "libv90modem", False),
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
            # The server_failure fixture needs 0.7s
            # after server termination. An artificially
            # short legacy grace must not interrupt it.
            grace = (
                0.2 if scenario == "server_failure"
                else 30
            )

            with patch(
                "orchestrator.FAILURE_CLEANUP_GRACE",
                grace,
            ):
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

            if scenario == "client_failure":
                assert result["server_failure_grace_completed"], result
                assert result["server"]["stop_reason"] is None, result
                assert result["server"]["returncode"] == 0, result
                assert "bundle_error" not in result["server"], result

            if scenario == "server_failure":
                assert result["client_failure_grace_completed"], result
                assert result["client"]["stop_reason"] is None, result
                assert result["client"]["returncode"] == 1, result
                assert "bundle_error" not in result["client"], result
                assert "bundle_error" not in result["server"], result
                assert not result["success"], result

                assert sorted(
                    p.name for p in (case / "client").iterdir()
                ) == ["fixture.tgz"], result

                assert sorted(
                    p.name for p in (case / "server").iterdir()
                ) == ["fixture.tgz"], result

                assert (
                    case / "client-started"
                ).exists(), result

            if scenario == "server_abort":
                assert result["client_abort_requested"], result
                assert result["client_failure_grace_completed"], result
                client = result["client"]
                assert client["stop_reason"] is None, result
                assert client["returncode"] == 1, result
                assert not client["forced"], result
                assert "bundle_error" not in client, result
                assert client["result"]["server_abort_requested"], result
                assert not result["success"], result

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
