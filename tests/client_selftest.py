"""Serial modem client tests with a simulated AT modem."""

import contextlib
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

sys.path.insert(
    0, str(ROOT / "runners/clients")
)

from configuration import load_config
from lab_cli import new_bundle, archive_bundle
from serial_modem import (
    request_server_abort,
    build_initialization,
    validate_dial,
    execute_session,
)


class VirtualModem:
    """AT command modem with binary echo and DCD."""

    def __init__(
        self,
        dial_response="CONNECT 33600",
        corrupt=False,
        ignore_dtr=False,
        silent=False,
        reject_command=None,
    ):
        self.buffer = bytearray()
        self.commands = []
        self.payload = bytearray()

        self.cd = False
        self.data_mode = False

        self._dtr = True

        self.dial_response = dial_response
        self.corrupt = corrupt
        self.ignore_dtr = ignore_dtr
        self.silent = silent
        self.reject_command = reject_command

    @property
    def in_waiting(self):
        return len(self.buffer)

    @property
    def dtr(self):
        return self._dtr

    @dtr.setter
    def dtr(self, value):
        self._dtr = bool(value)

        if not value and not self.ignore_dtr:
            self.cd = False
            self.data_mode = False

    def reset_input_buffer(self):
        self.buffer.clear()

    def write(self, payload):
        if self.data_mode:
            self.payload.extend(payload)

            if self.corrupt and payload:
                payload = (
                    bytes([payload[0] ^ 1])
                    + payload[1:]
                )

            self.buffer.extend(payload)

            return len(payload)

        command = payload.decode(
            "ascii"
        ).strip()

        self.commands.append(command)

        if command == self.reject_command:
            response = "ERROR"

        elif command.startswith("ATD") and (
            command != "AT&D2"
        ):
            response = self.dial_response

            if response.startswith("CONNECT"):
                self.cd = True
                self.data_mode = True

        else:
            response = "OK"

        if not self.silent:
            self.buffer.extend(
                ("\r\n" + response + "\r\n").encode()
            )

        return len(payload)

    def read(self, size=1):
        if not self.buffer:
            time.sleep(0.002)
            return b""

        data = bytes(self.buffer[:size])

        del self.buffer[:size]

        return data


class AbortingModem(VirtualModem):
    def __init__(self, during_data):
        super().__init__(dial_response=(
            "CONNECT 33600" if during_data else "RING"
        ))
        self.during_data = during_data
        self.abort_sent = False

    def write(self, payload):
        trigger = (
            self.data_mode if self.during_data
            else payload == b"ATD99" + bytes([13])
        )
        written = super().write(payload)

        if trigger and not self.abort_sent:
            self.abort_sent = True
            request_server_abort(None, None)

        return written


def main():
    config = load_config()

    directory = new_bundle(
        config, "client-selftest"
    )

    results = []

    def test(
        name,
        virtual,
        expected,
        modem=None,
        mode="auto",
        check=None,
    ):
        transcript = io.StringIO()

        with contextlib.redirect_stdout(
            io.StringIO()
        ):
            result = execute_session(
                virtual,
                modem or {},
                "99",
                mode,
                transcript,
                size=4096,
                rate=0,
                timeout=3,
                handshake=0.15,
                window=1024,
                idle_timeout=0.25,
                seed=2026,
            )

        (directory / f"{name}.log").write_text(
            transcript.getvalue(),
            encoding="utf-8",
        )

        passed = (
            result["success"] == expected
            and (
                check is None
                or bool(check(result, virtual))
            )
        )

        results.append({
            "test": name,
            "passed": passed,
            "result": result,
            "commands": virtual.commands,
            "payload_bytes": len(virtual.payload),
        })

        print(
            f"[{'PASS' if passed else 'FAIL'}] {name}",
            flush=True,
        )

    try:
        test(
            "binary_call",
            VirtualModem(),
            True,
            check=lambda r, m: (
                r["roundtrip"]["verified_bytes"] == 4096
                and r["roundtrip"]["hash_match"]
                and len(m.payload) == 4096
                and r["hangup_confirmed"]
                and not m.dtr
            ),
        )

        test(
            "custom_mode_profile",
            VirtualModem(),
            True,
            modem={
                "init_commands": [
                    "ATX3",
                ],
                "mode_commands": {
                    "v90": [
                        "AT+MS=V90",
                    ],
                },
            },
            mode="v90",
            check=lambda r, m: (
                "ATX3" in m.commands
                and "AT+MS=V90" in m.commands
                and "AT&D2" in m.commands
            ),
        )

        test(
            "busy",
            VirtualModem(
                dial_response="BUSY"
            ),
            False,
            check=lambda r, m: (
                r.get("error") == "BUSY"
                and not r["connected"]
                and not m.payload
                and not m.dtr
            ),
        )

        test(
            "no_carrier",
            VirtualModem(
                dial_response="NO CARRIER"
            ),
            False,
            check=lambda r, m: (
                r.get("error") == "NO CARRIER"
                and not r["connected"]
                and not m.dtr
            ),
        )

        test(
            "rejected_initialization",
            VirtualModem(
                reject_command="AT&D2"
            ),
            False,
            check=lambda r, m: (
                r.get("error") == "ERROR"
                and "ATD99" not in m.commands
                and not m.dtr
            ),
        )

        test(
            "corrupted_payload",
            VirtualModem(
                corrupt=True
            ),
            False,
            check=lambda r, m: (
                r["roundtrip"]["status"]
                == "data_mismatch"
                and r["hangup_requested"]
                and r["hangup_confirmed"]
            ),
        )

        test(
            "handshake_timeout",
            VirtualModem(
                dial_response="RING"
            ),
            False,
            check=lambda r, m: (
                "AT response timeout"
                in r.get("error", "")
                and not r["connected"]
                and not m.dtr
            ),
        )

        test(
            "unconfirmed_hangup",
            VirtualModem(
                ignore_dtr=True
            ),
            False,
            check=lambda r, m: (
                r["data_success"]
                and r["hangup_requested"]
                and not r["hangup_confirmed"]
            ),
        )

        for during_data in (False, True):
            test(
                "server_abort_data" if during_data
                else "server_abort_handshake",
                AbortingModem(during_data),
                False,
                modem={"diagnostic_commands": ["ATI6"]},
                check=lambda r, m: (
                    m.abort_sent
                    and "ATD99" in m.commands
                    and r.get("server_abort_requested") is True
                    and not r.get("interrupted")
                    and r.get("hangup_requested") is True
                    and r.get("carrier_after_hangup") is False
                    and r.get("diagnostics", {}).get(
                        "command_mode_confirmed"
                    ) is True
                    and not m.dtr
                    and (
                        not m.during_data or (
                            r.get("roundtrip", {}).get("status") == "cancelled"
                            and r["roundtrip"]["sent_bytes"] > 0
                            and r["hangup_confirmed"]
                        )
                    )
                ),
            )

        invalid_profiles = [
            {"mode_commands": {}},
            {
                "mode_commands": {
                    "v90": [],
                },
            },
            {
                "mode_commands": {
                    "v90": [
                        "ATZ\rATD99",
                    ],
                },
            },
        ]

        rejected = 0

        for modem in invalid_profiles:
            try:
                build_initialization(
                    modem, "v90"
                )
            except ValueError:
                rejected += 1

        passed = (
            rejected == len(invalid_profiles)
        )

        results.append({
            "test": "invalid_mode_profiles",
            "passed": passed,
            "rejected": rejected,
        })

        print(
            f"[{'PASS' if passed else 'FAIL'}] "
            "invalid_mode_profiles",
            flush=True,
        )

        invalid_numbers = (
            "",
            "99;",
            "99\rATH",
            "sip:user@host",
        )

        rejected = 0

        for number in invalid_numbers:
            try:
                validate_dial(number)
            except ValueError:
                rejected += 1

        passed = (
            rejected == len(invalid_numbers)
        )

        results.append({
            "test": "invalid_dial_strings",
            "passed": passed,
            "rejected": rejected,
        })

        print(
            f"[{'PASS' if passed else 'FAIL'}] "
            "invalid_dial_strings",
            flush=True,
        )

    except Exception as exc:
        results.append({
            "test": "test_harness",
            "passed": False,
            "error": str(exc),
        })

        print(f"[FAIL] {exc}", flush=True)

    passed = sum(
        bool(item["passed"])
        for item in results
    )

    summary = {
        "passed": passed,
        "total": 12,
        "success": (
            passed == len(results) == 12
        ),
        "tests": results,
    }

    (directory / "result.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"\nPassed: {passed}/12",
        flush=True,
    )

    archived = archive_bundle(directory)

    return (
        0 if summary["success"] and archived == 0
        else 1
    )


if __name__ == "__main__":
    sys.exit(main())
