"""Manual and repeated call tests without physical hardware."""

import argparse
import copy
import io
import json
import os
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

from call_series import (
    repeat_calls,
    stop_reason,
)

from orchestrator import (
    READY,
    build_manual_plan,
    supervise_manual,
)


def successful_call():
    return {
        "success": True,
        "elapsed_seconds": 1,
        "client": {
            "returncode": 0,
            "forced": False,
            "result": {
                "connected": True,
                "connect": "CONNECT 56000",
                "hangup_requested": True,
                "hangup_confirmed": True,
                "carrier_after_hangup": False,
                "roundtrip": {
                    "verified_bytes": 65536,
                    "hash_match": True,
                },
            },
        },
        "server": {
            "returncode": 0,
            "forced": False,
            "result": {
                "connected": True,
                "rx_bytes": 65536,
                "tx_bytes": 65536,
            },
        },
        "capture": {
            "status": "failed",
            "success": False,
        },
    }


def run_series(reports, count=None, archive=True):
    calls = []
    delays = []

    def execute(index):
        calls.append(index)

        return (
            copy.deepcopy(reports[index - 1]),
            archive,
            f"fixture-{index}.tgz",
        )

    summary = repeat_calls(
        count if count is not None else len(reports),
        2,
        execute,
        pause=delays.append,
        notify=lambda message: None,
    )

    return summary, calls, delays


def fixture(server, scenario):
    directory = Path(
        os.environ["MODEMLAB_ARTIFACT_DIR"]
    )

    if scenario == "startup_failure":
        return 1

    print(
        READY[server],
        flush=True,
    )

    time.sleep(0.4)

    result = {
        "success": True,
        "capture": {
            "status": "failed",
            "success": False,
        },
    }

    result["connected"] = True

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

    return 0


def manual_case(directory, server, scenario="normal"):
    case = directory / (
        "manual-" + server + "-" + scenario
    )

    case.mkdir()

    plan = {
        "server_name": server,
        "extension": "999",
        "startup_timeout": 3,
        "manual_timeout": 5,
        "server_command": [
            sys.executable,
            str(Path(__file__).resolve()),
            "--fixture",
            server,
            scenario,
        ],
    }

    report = supervise_manual(
        case,
        plan,
        show=False,
    )

    (case / "result.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )

    assert not (
        case / "client"
    ).exists()

    assert report["physical_client_opened"] is False
    assert report["roundtrip_verified"] is False

    return report


def main():
    config = load_config()

    directory = new_bundle(
        config, "repetition-selftest"
    )

    results = []

    def check(name, function):
        try:
            function()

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

    def repeat_success():
        summary, calls, delays = run_series(
            [successful_call() for _ in range(3)]
        )

        assert summary["success"]
        assert summary["passed"] == 3
        assert calls == [1, 2, 3]
        assert delays == [2, 2]

    def handshake_failure():
        failed = successful_call()

        failed["success"] = False

        failed["client"]["returncode"] = 1

        failed["client"]["result"].update({
            "connected": False,
            "hangup_confirmed": False,
            "carrier_after_hangup": False,
            "error": "NO CARRIER",
        })

        summary, calls, delays = run_series(
            [failed, successful_call()]
        )

        assert calls == [1, 2]
        assert delays == [2]
        assert summary["passed"] == 1
        assert summary["failed"] == 1
        assert summary["stop_reason"] is None
        assert not summary["success"]

    def recovered_failure():
        failed = successful_call()

        failed.update({
            "success": False,
            "server_ready": True,
            "error": "Server failed during client session",
            "client_failure_grace_completed": True,
        })

        failed["client"]["returncode"] = 1
        failed["server"]["returncode"] = 1

        failed["client"]["result"].update({
            "success": False,
            "connected": False,
            "hangup_confirmed": False,
            "carrier_after_hangup": False,
            "error": "NO CARRIER",
            "diagnostics": {
                "command_mode_confirmed": True,
            },
        })

        return failed

    def recovered_server_failure():
        failed = recovered_failure()

        summary, calls, delays = run_series(
            [failed, successful_call()]
        )

        assert calls == [1, 2], summary
        assert delays == [2], summary
        assert summary["passed"] == 1, summary
        assert summary["failed"] == 1, summary
        assert summary["stop_reason"] is None, summary
        assert not summary["success"], summary

    def recovered_connected_failure():
        failed = recovered_failure()

        failed["client"]["result"].update({
            "connected": True,
            "hangup_confirmed": True,
        })

        assert stop_reason(failed, True) is None

    def unsafe_server_failure():
        changes = (
            (
                ("client_failure_grace_completed",),
                False,
            ),
            (
                ("client", "result",
                 "carrier_after_hangup"),
                True,
            ),
            (
                ("client", "result",
                 "carrier_after_hangup"),
                None,
            ),
            (
                ("client", "result", "diagnostics",
                 "command_mode_confirmed"),
                False,
            ),
            (
                ("client", "result", "interrupted"),
                True,
            ),
            (
                ("client", "result", "hangup_error"),
                "DTR failure",
            ),
            (
                ("client", "stop_reason"),
                "supervisor_cleanup",
            ),
            (
                ("server", "returncode"),
                None,
            ),
            (
                ("server", "forced"),
                True,
            ),
            (
                ("server", "result",
                 "runtime_cleanup_error"),
                "cleanup failure",
            ),
            (
                ("server", "bundle_error"),
                "missing bundle",
            ),
            (
                ("server", "result", "interrupted"),
                True,
            ),
            (
                ("error",),
                "Unrelated supervision failure",
            ),
        )

        for path, value in changes:
            failed = recovered_failure()
            target = failed

            for key in path[:-1]:
                target = target[key]

            target[path[-1]] = value

            summary, calls, delays = run_series(
                [failed, successful_call()]
            )

            assert calls == [1], (path, summary)
            assert not delays, (path, summary)
            assert summary["stop_reason"], (
                path, summary
            )

    def corrupted_data():
        failed = successful_call()

        failed["success"] = False

        failed["client"]["result"][
            "roundtrip"
        ]["hash_match"] = False

        summary, calls, _ = run_series(
            [failed, successful_call()]
        )

        assert calls == [1, 2]
        assert summary["failed"] == 1

    def unsafe_carrier():
        for carrier in (True, None):
            failed = successful_call()

            failed["client"]["result"][
                "carrier_after_hangup"
            ] = carrier

            summary, calls, delays = run_series(
                [failed, successful_call()]
            )

            assert calls == [1]
            assert not delays

            assert summary["stop_reason"] == (
                "carrier_not_confirmed_inactive"
            )

            assert not summary["success"]

    def unconfirmed_hangup():
        failed = successful_call()

        failed["client"]["result"][
            "hangup_confirmed"
        ] = False

        assert stop_reason(failed, True) == (
            "hangup_not_confirmed"
        )

    def missing_hangup_request():
        failed = successful_call()

        failed["client"]["result"][
            "hangup_requested"
        ] = False

        assert stop_reason(failed, True) == (
            "hangup_not_requested"
        )

    def forced_teardown():
        failed = successful_call()
        failed["server"]["forced"] = True

        summary, calls, _ = run_series(
            [failed, successful_call()]
        )

        assert calls == [1]

        assert summary["stop_reason"] == (
            "server_forced_teardown"
        )

    def archive_failure():
        summary, calls, _ = run_series(
            [successful_call(), successful_call()],
            archive=False,
        )

        assert calls == [1]
        assert summary["stop_reason"] == (
            "archive_failure"
        )

        assert not summary["success"]

    def missing_child_bundle():
        failed = successful_call()

        failed["server"]["bundle_error"] = (
            "Missing child bundle"
        )

        assert stop_reason(failed, True) == (
            "server_bundle_error"
        )

    def cleanup_failure():
        failed = successful_call()

        failed["client"]["result"][
            "close_error"
        ] = "Serial close failed"

        assert stop_reason(failed, True) == (
            "client_close_error"
        )

    def interrupt_call():
        report = successful_call()
        report["interrupted"] = True

        summary, calls, delays = run_series(
            [report, successful_call()]
        )

        assert calls == [1]
        assert not delays
        assert summary["interrupted"]
        assert not summary["success"]

    def interrupt_delay():
        calls = []

        def execute(index):
            calls.append(index)

            return (
                successful_call(),
                True,
                "fixture.tgz",
            )

        def pause(seconds):
            raise KeyboardInterrupt

        summary = repeat_calls(
            3,
            5,
            execute,
            pause=pause,
            notify=lambda message: None,
        )

        assert calls == [1]
        assert summary["interrupted"]
        assert summary["not_executed"] == 2

    def invalid_series():
        def never(index):
            raise AssertionError(
                "Unexpected execution"
            )

        for count, delay in (
            (0, 5),
            (-1, 5),
            (1, -1),
            (1, float("nan")),
            (1, float("inf")),
        ):
            try:
                repeat_calls(
                    count, delay, never
                )
            except ValueError:
                continue

            raise AssertionError(
                "Invalid series accepted"
            )

    def manual_plan():
        args = argparse.Namespace(
            modem="manual",
            server="binmodem",
            mode="v90",
            repeat=1,
            client_mode="auto",
            dial=None,
            size=None,
            rate=None,
            handshake_timeout=None,
            wait=120,
            timeout=60,
            startup_timeout=30,
            idle_timeout=30,
            window=4096,
            seed=2026,
        )

        # Manual planning must not depend on physical
        # modem configuration or serial assignments.
        isolated_config = {
            "servers": {
                "binmodem": {
                    "extension": "999",
                },
            },
        }

        plan = build_manual_plan(
            isolated_config, args
        )

        assert plan["kind"] == "manual"
        assert plan["extension"] == "999"
        assert "client_command" not in plan
        assert "--echo" in plan["server_command"]
        assert not plan["roundtrip_verified"]

        args.repeat = 2

        try:
            build_manual_plan(
                isolated_config, args
            )
        except ValueError:
            return

        raise AssertionError(
            "Unsafe manual repetition accepted"
        )

    def manual_normal(server):
        report = manual_case(
            directory, server
        )

        assert report["success"]
        assert report["server_ready"]

        assert report["capture"]["status"] == (
            "failed"
        )

    def manual_failure():
        report = manual_case(
            directory,
            "v90modem",
            "startup_failure",
        )

        assert not report["success"]
        assert not report["server_ready"]

    checks = (
        ("repeat_success", repeat_success),
        ("handshake_failure", handshake_failure),
        ("recovered_server_failure",
         recovered_server_failure),
        ("recovered_connected_failure",
         recovered_connected_failure),
        ("unsafe_server_failure",
         unsafe_server_failure),
        ("corrupted_data", corrupted_data),
        ("unsafe_carrier", unsafe_carrier),
        ("unconfirmed_hangup", unconfirmed_hangup),
        ("missing_hangup_request", missing_hangup_request),
        ("forced_teardown", forced_teardown),
        ("archive_failure", archive_failure),
        ("missing_child_bundle", missing_child_bundle),
        ("cleanup_failure", cleanup_failure),
        ("interrupt_call", interrupt_call),
        ("interrupt_delay", interrupt_delay),
        ("invalid_series", invalid_series),
        ("manual_plan", manual_plan),
        ("manual_v90modem", lambda: manual_normal("v90modem")),
        ("manual_dmodem", lambda: manual_normal("dmodem")),
        ("manual_libv90modem", lambda: manual_normal("libv90modem")),
        ("manual_binmodem", lambda: manual_normal("binmodem")),
        ("manual_startup_failure", manual_failure),
    )

    for name, function in checks:
        check(name, function)

    passed = sum(
        entry["passed"] for entry in results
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

    archived = archive_bundle(directory)

    return (
        0
        if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(
        fixture(*sys.argv[2:])
        if len(sys.argv) > 1
        and sys.argv[1] == "--fixture"
        else main()
    )
