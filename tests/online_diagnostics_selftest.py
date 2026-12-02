"""Simulated Agere online and offline diagnostic collection."""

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
from serial_modem import (
    ATSession,
    carrier_state,
    execute_session,
)
from online_diagnostics import prepare, capture
from client_selftest import VirtualModem


class OnlineModem(VirtualModem):
    def __init__(
        self,
        s2=43,
        s12=1,
        escape_ok=True,
        reject_online=False,
        reject_register=False,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.s2 = s2
        self.s12 = s12
        self.escape_ok = escape_ok
        self.reject_online = reject_online
        self.reject_register = reject_register

        self.events = []
        self.awaiting_page = False

    def write(self, payload):
        if self.awaiting_page:
            assert payload == b" "

            self.awaiting_page = False
            self.events.append(
                ("page", bool(self.cd))
            )

            self.buffer.extend(
                b"\r\nPAGE TWO\r\n"
                b"Call Termination Cause 0\r\n"
                b"OK\r\n"
            )

            return len(payload)

        if payload in (b"ATS2?\r", b"ATS12?\r"):
            assert not self.cd
            assert not self.data_mode

            command = payload.decode().strip()
            self.commands.append(command)

            if self.reject_register:
                self.buffer.extend(b"\r\nERROR\r\n")

            else:
                value = (
                    self.s2
                    if command == "ATS2?"
                    else self.s12
                )

                self.buffer.extend(
                    f"\r\n{value:03d}\r\nOK\r\n"
                    .encode()
                )

            return len(payload)

        if self.data_mode and payload == b"+++":
            self.events.append(
                ("escape", bool(self.cd))
            )

            if self.escape_ok:
                self.data_mode = False
                self.buffer.extend(b"\r\nOK\r\n")

            else:
                super().write(payload)
                self.buffer.extend(b"\r\n")

            return len(payload)

        if payload == b"ATI11\r" and not self.data_mode:
            self.events.append(
                ("ATI11", bool(self.cd))
            )

            self.commands.append("ATI11")

            if self.cd and self.reject_online:
                self.buffer.extend(b"\r\nERROR\r\n")

            else:
                self.awaiting_page = True

                self.buffer.extend(
                    b"\r\nPAGE ONE\r\n"
                    b"Estimated Noise Level 152\r\n"
                    b"Press any key to continue; ESC to quit\r\n"
                )

            return len(payload)

        return super().write(payload)


def main():
    directory = new_bundle(
        load_config(),
        "online-diagnostics-selftest",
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
                f"[FAIL] {name}: {exc!r}",
                flush=True,
            )

    def run_case(port, name, enabled=True):
        modem = resolve_modem({
            "profile": "agere",
            "online_diagnostics": enabled,
        })

        transcript = io.StringIO()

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

        (directory / (name + ".log")).write_text(
            transcript.getvalue(),
            encoding="utf-8",
        )

        return result

    def online_and_offline():
        port = OnlineModem()

        result = run_case(
            port, "online-and-offline"
        )

        assert result["success"], result

        online = result["online_diagnostics"]
        offline = result["diagnostics"]

        assert online["status"] == "complete", online
        assert offline["status"] == "complete", offline

        assert online["escape_confirmed"]
        assert not online["escape_uncertain"]
        assert online["carrier_at_completion"] is True

        assert online["responses"][0]["pagination_keys"] == 1
        assert "Estimated Noise Level" in (
            online["responses"][0]["response"]
        )

        assert "PAGE TWO" in (
            online["responses"][0]["response"]
        )

        assert port.events == [
            ("escape", True),
            ("ATI11", True),
            ("page", True),
            ("ATI11", False),
            ("page", False),
        ]

        assert len(port.payload) == 4096
        assert result["roundtrip"]["hash_match"]

        assert not port.dtr
        assert not port.cd

        return result

    def disabled():
        port = OnlineModem()

        result = run_case(
            port, "disabled", enabled=False
        )

        assert result["success"]
        assert result["online_diagnostics"]["reason"] == "disabled"

        assert "ATS2?" not in port.commands
        assert "ATS12?" not in port.commands

        assert port.events == [
            ("ATI11", False),
            ("page", False),
        ]

    def invalid_profiles():
        for profile, value in (
            ("usr-courier", True),
            ("usr-sportster", True),
            ("generic", True),
            ("agere", "true"),
            ("agere", 1),
        ):
            try:
                resolve_modem({
                    "profile": profile,
                    "online_diagnostics": value,
                })

            except ValueError:
                continue

            raise AssertionError(
                "Invalid online profile accepted"
            )

    def unsupported_escape():
        for label, kwargs, reason in (
            (
                "disabled-escape",
                {"s2": 255},
                "unsupported_escape_character",
            ),
            (
                "zero-guard",
                {"s12": 0},
                "zero_escape_guard_time",
            ),
        ):
            port = OnlineModem(**kwargs)

            result = run_case(port, label)

            assert result["success"]

            assert result[
                "online_diagnostics"
            ]["reason"] == reason

            assert ("escape", True) not in port.events

    def rejected_register():
        port = OnlineModem(
            reject_register=True
        )

        result = run_case(
            port, "rejected-register"
        )

        assert result["success"]

        assert result[
            "online_diagnostics"
        ]["reason"] == (
            "escape_register_query_rejected"
        )

        assert ("escape", True) not in port.events

    def failed_escape():
        port = OnlineModem(
            escape_ok=False
        )

        result = run_case(
            port, "failed-escape"
        )

        assert not result["success"]

        assert result["data_success"]
        assert result["roundtrip"]["hash_match"]

        online = result["online_diagnostics"]

        assert online["escape_attempted"]
        assert online["escape_uncertain"]
        assert not online["escape_confirmed"]

        assert ("ATI11", True) not in port.events
        assert ("ATI11", False) in port.events

        assert len(port.payload) == 4099
        assert not port.dtr

        return result

    def rejected_online_query():
        port = OnlineModem(
            reject_online=True
        )

        result = run_case(
            port, "rejected-online-query"
        )

        assert result["success"]

        online = result["online_diagnostics"]

        assert online["status"] == "failed"
        assert online["escape_confirmed"]
        assert not online["escape_uncertain"]

        assert result["diagnostics"]["status"] == "complete"
        assert len(port.payload) == 4096

    def incomplete_roundtrip():
        port = OnlineModem(
            corrupt=True
        )

        result = run_case(
            port, "incomplete-roundtrip"
        )

        assert not result["success"]

        assert result[
            "online_diagnostics"
        ]["reason"] == "roundtrip_not_verified"

        assert ("escape", True) not in port.events

    def inactive_carrier():
        port = OnlineModem()

        modem = resolve_modem({
            "profile": "agere",
            "online_diagnostics": True,
        })

        session = ATSession(
            port, io.StringIO()
        )

        with contextlib.redirect_stdout(io.StringIO()):
            report = prepare(
                port,
                session,
                modem,
                carrier_state,
            )

            assert report["status"] == "ready"

            capture(
                port,
                session,
                carrier_state,
                report,
                True,
            )

        assert report["status"] == "skipped"
        assert not report["escape_attempted"]
        assert not port.events

    def pending_data():
        port = OnlineModem()

        modem = resolve_modem({
            "profile": "agere",
            "online_diagnostics": True,
        })

        session = ATSession(
            port, io.StringIO()
        )

        with contextlib.redirect_stdout(io.StringIO()):
            report = prepare(
                port,
                session,
                modem,
                carrier_state,
            )

            port.cd = True
            port.data_mode = True

            port.buffer.clear()
            port.buffer.extend(b"unexpected-data")

            capture(
                port,
                session,
                carrier_state,
                report,
                True,
            )

        assert report["status"] == "failed"
        assert not report["escape_attempted"]
        assert not report["escape_uncertain"]

        assert bytes(port.buffer) == b"unexpected-data"
        assert not port.events

    checks = (
        ("online_and_offline_ati11", online_and_offline),
        ("disabled", disabled),
        ("invalid_profiles", invalid_profiles),
        ("unsupported_escape_settings", unsupported_escape),
        ("rejected_register_query", rejected_register),
        ("failed_escape_detected", failed_escape),
        ("rejected_online_query", rejected_online_query),
        ("incomplete_roundtrip", incomplete_roundtrip),
        ("inactive_carrier", inactive_carrier),
        ("pending_receive_data", pending_data),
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
        0
        if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
