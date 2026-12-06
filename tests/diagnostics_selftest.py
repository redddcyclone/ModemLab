"""Simulated physical modem diagnostic tests."""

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
from modem_profiles import resolve_modem

from post_call_diagnostics import (
    collect,
    validate_diagnostic_commands,
)

from serial_modem import (
    ATSession,
    carrier_state,
    execute_session,
)

from client_selftest import VirtualModem


class DiagnosticModem(VirtualModem):
    def __init__(
        self,
        paginated=False,
        unterminated=False,
        reject=False,
        silent_query=False,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.paginated = paginated
        self.unterminated = unterminated
        self.reject = reject
        self.silent_query = silent_query

        self.awaiting_page = False
        self.page_keys = 0

    def write(self, payload):
        if self.awaiting_page:
            assert payload == b" "
            assert not self.cd
            assert self.dtr

            self.awaiting_page = False
            self.page_keys += 1

            self.buffer.extend(
                b"\r\nPAGE TWO\r\n"
                b"Retrains 2\r\n"
                b"Connection Time              (msec) 19693\r\n"
                b"OK\r\n"
            )

            return len(payload)

        if (
            not self.data_mode
            and payload in (b"ATI6\r", b"ATI11\r")
        ):
            assert not self.cd
            assert self.dtr

            command = payload.decode().strip()

            self.commands.append(command)

            if command == "ATI6":
                if self.reject:
                    response = b"\r\nERROR\r\n"

                elif self.silent_query:
                    response = b"\r\nPartial response\r\n"

                else:
                    response = (
                        b"\r\nLink Diagnostics\r\n"
                        b"Blocks resent 3\r\nOK\r\n"
                    )

            elif self.paginated:
                self.awaiting_page = True

                response = (
                    b"\r\nPAGE ONE\r\n"
                    b"Protocol LAPM\r\n"
                    b"Press any key to continue; ESC to quit"
                )

                if not self.unterminated:
                    response += b"\r\n"

            else:
                response = (
                    b"\r\nModulation V.90\r\nOK\r\n"
                )

            self.buffer.extend(response)

            return len(payload)

        return super().write(payload)


def direct(port, commands, **overrides):
    result = {
        "dial_attempted": True,
        "connected": True,
        "hangup_requested": True,
        "hangup_confirmed": True,
        "carrier_after_hangup": False,
    }

    result.update(overrides)

    port.dtr = False

    transcript = io.StringIO()

    with contextlib.redirect_stdout(io.StringIO()):
        report = collect(
            port,
            ATSession(port, transcript),
            {"diagnostic_commands": commands},
            result,
            carrier_state,
            timeout=0.1,
        )

    return report, result


def main():
    directory = new_bundle(
        load_config(), "diagnostics-selftest"
    )

    results = []

    def check(name, callback):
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
                f"[FAIL] {name}: {exc}",
                flush=True,
            )

    def profile_defaults():
        expected = {
            "usr-courier": ["ATI6", "ATI11"],
            "usr-sportster": ["ATI6", "ATI11"],
            "agere": ["ATI11"],
            "generic": [],
        }

        for name, commands in expected.items():
            modem = resolve_modem({"profile": name})

            assert modem["diagnostic_commands"] == commands

        return expected

    def overrides():
        modem = resolve_modem({
            "profile": "agere",
            "diagnostic_commands": ["ati6"],
        })

        assert modem["diagnostic_commands"] == ["ATI6"]

        modem = resolve_modem({
            "profile": "usr-courier",
            "diagnostic_commands": [],
        })

        assert modem["diagnostic_commands"] == []

    def invalid_queries():
        for commands in (
            "ATI6",
            ["ATZ"],
            ["AT&F"],
            ["ATD99"],
            ["ATA"],
            ["ATI2"],
            ["ATI6;ATD99"],
            ["ATI6\rATZ"],
            ["ATI6", "ati6"],
            ["ATI6"] * 9,
        ):
            try:
                validate_diagnostic_commands(commands)
            except ValueError:
                continue

            raise AssertionError(
                f"Invalid query accepted: {commands!r}"
            )

    def successful_call():
        port = DiagnosticModem(paginated=True)
        transcript = io.StringIO()

        modem = resolve_modem({
            "profile": "usr-courier",
        })

        with contextlib.redirect_stdout(io.StringIO()):
            result = execute_session(
                port,
                modem,
                "99",
                "auto",
                transcript,
                size=4096,
                rate=0,
                timeout=3,
                handshake=0.15,
                window=1024,
                idle_timeout=0.25,
                seed=2026,
            )

        (directory / "successful-call.log").write_text(
            transcript.getvalue(),
            encoding="utf-8",
        )

        assert result["success"]
        assert result["roundtrip"]["hash_match"]
        assert result["diagnostics"]["status"] == "complete"

        responses = result["diagnostics"]["responses"]

        assert "Blocks resent 3" in responses[0]["response"]
        assert "PAGE ONE" in responses[1]["response"]
        assert "PAGE TWO" in responses[1]["response"]
        assert responses[1]["pagination_keys"] == 1
        assert "Connection Time" in responses[1]["response"]
        assert responses[1]["terminal"] == "OK"

        assert port.page_keys == 1
        assert not port.dtr
        assert not port.cd

        assert port.commands.index("ATD99") < (
            port.commands.index("ATI6")
        )

        assert len(port.payload) == 4096

        return result

    def unterminated_prompt():
        port = DiagnosticModem(
            paginated=True,
            unterminated=True,
        )

        report, _ = direct(port, ["ATI11"])

        assert report["status"] == "complete"
        assert port.page_keys == 1
        assert "PAGE TWO" in report["responses"][0]["response"]
        assert not port.dtr

        return report

    def rejected_query():
        port = DiagnosticModem(reject=True)

        report, _ = direct(
            port, ["ATI6", "ATI11"]
        )

        assert report["status"] == "partial"

        assert [
            entry["status"]
            for entry in report["responses"]
        ] == ["rejected", "ok"]

        assert not port.dtr

        return report

    def timeout():
        port = DiagnosticModem(silent_query=True)

        report, _ = direct(
            port, ["ATI6", "ATI11"]
        )

        assert report["status"] == "failed"

        assert report["responses"][0]["status"] == "timeout"

        assert "Partial response" in (
            report["responses"][0]["response"]
        )

        assert "ATI11" not in port.commands
        assert not port.dtr

        return report

    def active_carrier():
        port = DiagnosticModem(ignore_dtr=True)
        port.cd = True

        report, _ = direct(
            port, ["ATI6"],
            carrier_after_hangup=True,
        )

        assert report["status"] == "skipped"
        assert not port.commands

        return report

    def unknown_carrier():
        port = DiagnosticModem()

        report, _ = direct(
            port, ["ATI6"],
            carrier_after_hangup=None,
        )

        assert report["status"] == "skipped"
        assert not port.commands

    def unconfirmed_hangup():
        port = DiagnosticModem()

        report, _ = direct(
            port, ["ATI11"],
            hangup_confirmed=False,
        )

        assert report["status"] == "skipped"
        assert not port.commands

    def no_dial_attempt():
        port = DiagnosticModem()

        report, _ = direct(
            port, ["ATI11"],
            dial_attempted=False,
        )

        assert report["status"] == "skipped"
        assert not port.commands

    def failed_handshake():
        port = DiagnosticModem(
            dial_response="NO CARRIER"
        )

        transcript = io.StringIO()

        with contextlib.redirect_stdout(io.StringIO()):
            result = execute_session(
                port,
                {"diagnostic_commands": ["ATI6"]},
                "99",
                "auto",
                transcript,
                size=4096,
                rate=0,
                timeout=3,
                handshake=0.15,
                window=1024,
                idle_timeout=0.25,
                seed=2026,
            )

        assert not result["success"]
        assert result["error"] == "NO CARRIER"
        assert result["diagnostics"]["status"] == "complete"
        assert not result["diagnostics"]["last_call_attribution_verified"]
        assert not port.dtr

        return result

    def disabled():
        port = DiagnosticModem()

        report, _ = direct(port, [])

        assert report["status"] == "skipped"
        assert not port.commands
        assert not port.dtr

    def interrupted():
        port = DiagnosticModem()

        report, _ = direct(
            port, ["ATI6"],
            interrupted=True,
        )

        assert report["status"] == "skipped"
        assert not port.commands

    def command_mode_failure():
        port = DiagnosticModem(
            reject_command="AT"
        )

        report, _ = direct(
            port, ["ATI6", "ATI11"]
        )

        assert report["status"] == "failed"
        assert not report["command_mode_confirmed"]
        assert port.commands == ["AT"]
        assert not port.dtr

        return report

    def diagnostic_failure_not_data_failure():
        port = DiagnosticModem(reject=True)

        with contextlib.redirect_stdout(io.StringIO()):
            result = execute_session(
                port,
                {"diagnostic_commands": ["ATI6"]},
                "99",
                "auto",
                io.StringIO(),
                size=4096,
                rate=0,
                timeout=3,
                handshake=0.15,
                window=1024,
                idle_timeout=0.25,
                seed=2026,
            )

        assert result["success"]
        assert result["roundtrip"]["hash_match"]
        assert result["diagnostics"]["status"] == "failed"
        assert not port.dtr

        return result

    def unexpected_connect():
        class UnexpectedConnectModem(DiagnosticModem):
            def write(self, payload):
                if payload == b"ATI11\r":
                    self.buffer.extend(
                        b"\r\nCONNECT 50666 V42bis\r\n"
                    )
                    return len(payload)
                return super().write(payload)

        report, _ = direct(
            UnexpectedConnectModem(), ["ATI11"]
        )

        assert report["status"] == "failed"
        assert report["responses"][0]["terminal"] == (
            "CONNECT 50666 V42bis"
        )

        return report

    checks = (
        ("unexpected_connect", unexpected_connect),
        ("profile_defaults", profile_defaults),
        ("local_overrides", overrides),
        ("invalid_queries", invalid_queries),
        ("successful_call_with_pagination", successful_call),
        ("unterminated_pagination_prompt", unterminated_prompt),
        ("rejected_query_continues", rejected_query),
        ("timeout_aborts_sequence", timeout),
        ("active_carrier", active_carrier),
        ("unknown_carrier", unknown_carrier),
        ("unconfirmed_hangup", unconfirmed_hangup),
        ("no_dial_attempt", no_dial_attempt),
        ("failed_handshake", failed_handshake),
        ("diagnostics_disabled", disabled),
        ("interrupted_call", interrupted),
        ("command_mode_failure", command_mode_failure),
        ("diagnostic_failure_preserves_roundtrip",
         diagnostic_failure_not_data_failure),
    )

    for name, callback in checks:
        check(name, callback)

    passed = sum(
        entry["passed"] for entry in results
    )

    summary = {
        "passed": passed,
        "total": len(checks),
        "success": passed == len(checks),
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
        0 if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
