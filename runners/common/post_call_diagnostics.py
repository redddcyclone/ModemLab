"""Collect native modem diagnostics after carrier loss."""

import math
import re
import time


MAX_COMMANDS = 8
MAX_RESPONSE = 65536

PAGE_PROMPT = (
    b"press any key to continue; esc to quit"
)


def validate_diagnostic_commands(commands):
    if not isinstance(commands, list):
        raise ValueError(
            "Diagnostic commands must be an array"
        )

    if len(commands) > MAX_COMMANDS:
        raise ValueError(
            "Too many diagnostic commands"
        )

    result = []

    for command in commands:
        if (
            not isinstance(command, str)
            or not re.fullmatch(
                r"(?:ATI[0-9]{0,2}|AT&V[0-9]?|AT%[LQ])",
                command.upper(),
            )
            or command.upper() == "ATI2"
        ):
            raise ValueError(
                f"Unsupported diagnostic query: {command!r}"
            )

        normalized = command.upper()

        if normalized in result:
            raise ValueError(
                f"Duplicate diagnostic query: {command}"
            )

        result.append(normalized)

    return result


def require_inactive(port, carrier):
    if carrier(port) is not False:
        raise RuntimeError(
            "Carrier is active or indeterminate"
        )


def query(
    port,
    session,
    carrier,
    command,
    timeout=5,
    expected_carrier=False,
):
    raw = bytearray()
    line = bytearray()

    entry = {
        "command": command,
        "expected_carrier": expected_carrier,
        "status": "failed",
        "terminal": None,
        "pagination_keys": 0,
        "response": "",
    }

    started = time.monotonic()

    def require_carrier():
        if carrier(port) is not expected_carrier:
            raise RuntimeError(
                "Unexpected carrier state during diagnostic query"
            )

    def write(data):
        require_carrier()

        if port.write(data) != len(data):
            raise RuntimeError(
                "Incomplete diagnostic write"
            )

    def advance_page():
        if command != "ATI11":
            raise RuntimeError(
                "Unexpected pagination prompt"
            )

        if entry["pagination_keys"] >= 1:
            raise RuntimeError(
                "Additional pagination is unsupported"
            )

        session.log("> [SPACE: diagnostic continuation]")

        write(b" ")

        entry["pagination_keys"] += 1

    def consume_line():
        value = bytes(line).strip()
        line.clear()

        if not value:
            return False

        message = value.decode(
            "ascii", errors="backslashreplace"
        )

        session.log(message)

        if (
            value.lower().rstrip(b".")
            == PAGE_PROMPT
        ):
            advance_page()
            return False

        upper = message.upper()

        if upper == "OK":
            require_carrier()

            entry["status"] = "ok"
            entry["terminal"] = message

            return True

        if (
            upper == "ERROR"
            or upper.startswith("+CME ERROR")
            or upper.startswith("+CMS ERROR")
        ):
            require_carrier()

            entry["status"] = "rejected"
            entry["terminal"] = message

            return True

        if (
            upper == "NO CARRIER"
            or upper == "BUSY"
            or upper == "NO ANSWER"
            or re.match(r"^CONNECT(?:\s|/|$)", upper) is not None
        ):
            entry["terminal"] = message

            raise RuntimeError(
                f"Unexpected modem result: {message}"
            )

        return False

    try:
        require_carrier()

        session.log(f"> {command}")

        write(command.encode("ascii") + b"\r")

        deadline = started + timeout
        next_carrier_check = started

        while time.monotonic() < deadline:
            now = time.monotonic()

            if now >= next_carrier_check:
                require_carrier()
                next_carrier_check = now + 0.25

            byte = port.read(1)

            if not byte:
                # Some firmware revisions do not terminate
                # their pagination prompt with CR/LF.
                if (
                    bytes(line).strip().lower().rstrip(b".")
                    == PAGE_PROMPT
                ):
                    consume_line()

                continue

            raw.extend(byte)

            if len(raw) > MAX_RESPONSE:
                raise RuntimeError(
                    "Diagnostic response exceeded limit"
                )

            if byte in (b"\r", b"\n"):
                if consume_line():
                    break
            else:
                line.extend(byte)

        else:
            entry["status"] = "timeout"
            entry["error"] = (
                f"Diagnostic response timeout: {command}"
            )

    except Exception as exc:
        entry["error"] = str(exc)

    finally:
        entry["response"] = raw.decode(
            "ascii", errors="backslashreplace"
        )

        entry["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

    if "error" in entry:
        session.log(
            "[WARNING] " + entry["error"]
        )

    return entry


def collect(
    port,
    session,
    modem,
    result,
    carrier,
    timeout=5,
):
    if (
        not math.isfinite(timeout)
        or timeout <= 0
        or timeout > 10
    ):
        raise ValueError(
            "Invalid diagnostic timeout"
        )

    commands = validate_diagnostic_commands(
        modem.get("diagnostic_commands", [])
    )

    report = {
        "status": "skipped",
        "reason": None,
        "requested_commands": commands,
        "responses": [],
        "command_mode_confirmed": False,
        "last_call_attribution_verified": False,
    }

    def skip(reason):
        report["reason"] = reason
        return report

    if not commands:
        return skip("no_queries_configured")

    if result.get("interrupted"):
        return skip("call_interrupted")

    if not result.get("dial_attempted"):
        return skip("no_dial_attempt")

    if (
        not result.get("hangup_requested")
        or result.get("hangup_error")
    ):
        return skip("hangup_not_confirmed_safe")

    if (
        result.get("carrier_after_hangup") is not False
        or carrier(port) is not False
    ):
        return skip("carrier_not_inactive")

    if (
        result.get("connected")
        and not result.get("hangup_confirmed")
    ):
        return skip("unconfirmed_connected_hangup")

    report["status"] = "failed"

    session.log(
        "\n===== POST-CALL DIAGNOSTICS ====="
    )

    try:
        require_inactive(port, carrier)

        session.log("> DTR ON (diagnostic queries)")
        port.dtr = True

        time.sleep(0.25)

        require_inactive(port, carrier)

        # Remove pending DATA and unsolicited disconnect
        # responses before confirming command mode.
        port.reset_input_buffer()

        probe = query(
            port, session, carrier, "AT", timeout
        )

        report["command_mode_probe"] = probe

        if probe["status"] != "ok":
            report["reason"] = (
                "command_mode_not_confirmed"
            )

        else:
            report["command_mode_confirmed"] = True

            for command in commands:
                entry = query(
                    port, session, carrier,
                    command, timeout,
                )

                report["responses"].append(entry)

                # An explicit ERROR is a complete
                # response. A timeout or ambiguous
                # response is not safe to continue.
                if entry["status"] not in (
                    "ok", "rejected"
                ):
                    report["reason"] = (
                        "diagnostic_sequence_aborted"
                    )
                    break

            passed = sum(
                entry["status"] == "ok"
                for entry in report["responses"]
            )

            if passed == len(commands):
                report["status"] = "complete"

            elif passed:
                report["status"] = "partial"

            else:
                report["status"] = "failed"

            if (
                report["status"] != "complete"
                and report["reason"] is None
            ):
                report["reason"] = (
                    "one_or_more_queries_rejected"
                )

    except KeyboardInterrupt:
        report["status"] = "interrupted"
        report["reason"] = "user_interrupted"
        result["interrupted"] = True

    except Exception as exc:
        report["status"] = "failed"
        report["reason"] = str(exc)

    finally:
        try:
            session.log("> DTR OFF (diagnostics complete)")
            port.dtr = False

            time.sleep(0.25)

            state = carrier(port)

            result["carrier_after_hangup"] = state

            report["final_carrier"] = state
            report["dtr_restored"] = True

            if state is not False:
                result["hangup_confirmed"] = False

                result["hangup_error"] = (
                    "Carrier not inactive after diagnostics"
                )

        except Exception as exc:
            report["dtr_restored"] = False
            report["cleanup_error"] = str(exc)

            result["hangup_confirmed"] = False

            result["hangup_error"] = (
                "Diagnostic teardown: " + str(exc)
            )

            result["carrier_after_hangup"] = None

    session.log(
        "[INFO] Diagnostic collection: "
        + report["status"]
    )

    return report
