"""Error-control policy and evidence tests."""

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "runners/common"))
sys.path.insert(0, str(ROOT / "runners/clients"))

from configuration import load_config
from lab_cli import new_bundle, archive_bundle

from error_control import (
    validate_policy,
    select_policy,
    physical_commands,
    policy_fields,
    configure_at,
    protocol_from_lines,
    binmodem_protocol,
    validate_server_policy,
    validate_peer,
    observe,
    verify_call_policy,
)

from serial_modem import (
    build_initialization,
    execute_session,
)

from client_selftest import VirtualModem


def rejected(callback):
    try:
        callback()
    except (ValueError, RuntimeError):
        return

    raise AssertionError("Invalid operation accepted")


def configuration():
    old = {"testing": {"error_control": "lapm"}}

    assert select_policy(old) == "auto"
    assert select_policy(old, "raw") == "raw"

    new = {
        "testing": {
            "error_control_policy": "lapm"
        },
    }

    assert select_policy(new) == "lapm"
    assert select_policy(new, "auto") == "auto"

    assert validate_policy("mnp") == "mnp"

    for value in ("invalid", "", True, None):
        rejected(lambda: validate_policy(value))


def profile_commands():
    expected = {
        "agere": {
            "raw": r"AT\N0",
            "lapm": r"AT\N4",
        },
        "usr-courier": {
            "raw": "AT&M0",
            "lapm": "AT&M5",
        },
        "usr-sportster": {
            "raw": "AT&M0",
            "lapm": "AT&M5",
        },
    }

    for profile, policies in expected.items():
        for policy, command in policies.items():
            modem = {
                "profile": profile,
                "error_control_policy": policy,
                "init_commands": ["ATX3"],
            }

            commands = build_initialization(
                modem, "auto"
            )

            assert command in commands

            assert commands.index("ATX3") < (
                commands.index(command)
            )

            assert commands.index(command) < (
                commands.index("AT&D2")
            )

    assert physical_commands({
        "profile": "generic",
        "error_control_policy": "auto",
    }) == []

    rejected(lambda: physical_commands({
        "profile": "generic",
        "error_control_policy": "raw",
    }))


def server_restrictions():
    for server in (
        "v90modem", "dmodem", "binmodem"
    ):
        for policy in ("auto", "raw", "lapm"):
            assert validate_server_policy(
                server, policy, "v90"
            ) == policy

    assert validate_server_policy(
        "libv90modem", "lapm", "v90"
    ) == "lapm"

    rejected(lambda: validate_server_policy(
        "libv90modem", "raw", "v90"
    ))

    rejected(lambda: validate_server_policy(
        "binmodem", "lapm", "hst"
    ))

    rejected(lambda: validate_peer(
        "binmodem", "raw", False
    ))

    validate_peer(
        "binmodem", "raw", True
    )

    validate_peer(
        "binmodem", "raw", False, smoke=True
    )

    validate_peer(
        "binmodem", "lapm", False
    )

    validate_peer(
        "binmodem", "auto", False
    )

    rejected(lambda: validate_peer(
        "binmodem", "lapm", True
    ))

    rejected(lambda: validate_peer(
        "dmodem", "raw", True
    ))


def result_codes():
    cases = (
        (["+ER: NONE"], "raw"),
        (["+ER: LAPM"], "lapm"),
        (["+ER: ALT"], "mnp"),
        (
            ["CONNECT 56000/ARQ/V90/LAPM/V42BIS"],
            "lapm",
        ),
        (["CONNECT 33600/NONE"], "raw"),
        (["CONNECT 33600/ARQ/MNP/MNP5"], "mnp"),
        (["CONNECT 33600"], "unknown"),
        (["CONNECT 33600/ARQ"], "unknown"),
        (["CONNECT 33600/V42BIS"], "unknown"),
        (["CONNECT 33600/MNP5"], "unknown"),
        (["+ER: NONE", "+ER: LAPM"], "conflict"),
        (
            ["+ER: LAPM", "CONNECT 33600/NONE"],
            "conflict",
        ),
        (
            ["ATI11", "Protocol Negotiation Result LAPM"],
            "unknown",
        ),
    )

    for lines, expected in cases:
        actual, evidence = protocol_from_lines(lines)

        assert actual == expected, (
            lines, expected, actual
        )


def native_protocols():
    for value, expected in (
        ("off", "raw"),
        ("V.42, FCS-16", "lapm"),
        ("V.42, FCS-32", "lapm"),
        ("MNP 4", "mnp"),
        ("", "unknown"),
        ("V.42bis", "unknown"),
    ):
        assert binmodem_protocol(value) == expected


def at_readback():
    for policy, expected in (
        ("raw", "1,0,1"),
        ("lapm", "3,3,5"),
    ):
        commands = []

        def command(text):
            commands.append(text)

            if text == "AT+ES?":
                return [
                    "+ES: " + expected, "OK"
                ]

            if text == "AT+ER?":
                return ["+ER: 1", "OK"]

            return ["OK"]

        result = policy_fields(policy)

        configure_at(
            command, policy, result
        )

        assert result["error_control_applied"]

        assert commands == [
            "AT+ES=" + expected,
            "AT+ES?",
            "AT+ER=1",
            "AT+ER?",
        ]

    result = policy_fields("lapm")

    rejected(lambda: configure_at(
        lambda text: ["OK"],
        "lapm",
        result,
    ))

    assert not result["error_control_applied"]


def physical_case(policy, connect, expected):
    port = VirtualModem(
        dial_response=connect
    )

    modem = {
        "profile": "usr-courier",
        "error_control_policy": policy,
    }

    with contextlib.redirect_stdout(io.StringIO()):
        result = execute_session(
            port, modem, "99", "auto",
            io.StringIO(),
            size=4096,
            rate=0,
            timeout=3,
            handshake=0.2,
            window=1024,
            idle_timeout=0.25,
            seed=2026,
        )

    assert result["success"] is expected, result

    assert result["error_control_verified"] is expected

    assert not port.dtr
    assert not port.cd

    if expected:
        assert len(port.payload) == 4096
        assert result["roundtrip"]["hash_match"]
    else:
        assert not port.payload

    return result


def physical_raw():
    return physical_case(
        "raw", "CONNECT 33600/NONE", True
    )


def physical_lapm():
    return physical_case(
        "lapm",
        "CONNECT 33600/ARQ/LAPM/V42BIS",
        True,
    )


def physical_mismatch():
    return physical_case(
        "lapm",
        "CONNECT 33600/ARQ/MNP/MNP5",
        False,
    )


def physical_unknown():
    return physical_case(
        "raw", "CONNECT 33600", False
    )


def combined_policy():
    def native(protocol):
        result = policy_fields("lapm")
        result["error_control_applied"] = True

        observe(result, protocol, ["fixture"])

        return {"result": result}

    plan = {
        "error_control_policy": "lapm"
    }

    report = {
        "success": True,
        "client": native("lapm"),
        "server": native("lapm"),
    }

    verify_call_policy(report, plan)

    assert report["success"]
    assert report["error_control_enforced"]

    report = {
        "success": True,
        "client": native("lapm"),
        "server": native("mnp"),
    }

    verify_call_policy(report, plan)

    assert not report["success"]
    assert not report["error_control_verified"]

    report = {
        "success": True,
        "server": native("lapm"),
    }

    verify_call_policy(
        report, dict(plan, kind="manual")
    )

    assert report["success"]

    report = {
        "success": True,
        "server": native("lapm"),
    }

    verify_call_policy(report, plan)

    assert not report["success"]

    report = {
        "success": True,
        "server": {"result": None},
    }

    verify_call_policy(report, plan)

    assert not report["success"]

    report = {"success": True}

    verify_call_policy(
        report, {"error_control_policy": "auto"}
    )

    assert report["success"]
    assert report["error_control_verified"] is None


def main():
    directory = new_bundle(
        load_config(), "error-control-selftest"
    )

    checks = (
        ("configuration_compatibility", configuration),
        ("physical_profile_commands", profile_commands),
        ("server_and_peer_restrictions", server_restrictions),
        ("explicit_protocol_evidence", result_codes),
        ("binmodem_native_protocols", native_protocols),
        ("at_selection_readback", at_readback),
        ("physical_raw", physical_raw),
        ("physical_lapm", physical_lapm),
        ("physical_mnp_rejected", physical_mismatch),
        ("unknown_protocol_rejected", physical_unknown),
        ("combined_call_policy", combined_policy),
    )

    results = []

    for name, callback in checks:
        try:
            detail = callback()

            results.append({
                "test": name,
                "passed": True,
                "detail": detail,
            })

            print(f"[PASS] {name}", flush=True)

        except Exception as exc:
            results.append({
                "test": name,
                "passed": False,
                "error": repr(exc),
            })

            print(
                f"[FAIL] {name}: {exc!r}",
                flush=True,
            )

    passed = sum(
        item["passed"]
        for item in results
    )

    summary = {
        "success": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {passed}/{len(checks)}",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0
        if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
