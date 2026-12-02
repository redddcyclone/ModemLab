"""Optional Agere diagnostics before physical carrier loss."""

import re
import time

from post_call_diagnostics import query


def prepare(port, session, modem, carrier):
    report = {
        "status": "skipped",
        "reason": None,
        "requested": bool(
            modem.get("online_diagnostics", False)
        ),
        "phase": "after_roundtrip_before_hangup",
        "escape_attempted": False,
        "escape_confirmed": False,
        "escape_uncertain": False,
        "command_mode_confirmed": False,
        "responses": [],
    }

    if not report["requested"]:
        report["reason"] = "disabled"
        return report

    if modem.get("profile") != "agere":
        raise ValueError(
            "Online diagnostics require the Agere profile"
        )

    if carrier(port) is not False:
        raise RuntimeError(
            "Carrier must be inactive before dialing"
        )

    session.log(
        "\n===== ONLINE DIAGNOSTIC PREFLIGHT ====="
    )

    registers = {}

    report["preflight"] = []

    for register in ("S2", "S12"):
        entry = query(
            port,
            session,
            carrier,
            "AT" + register + "?",
            timeout=5,
        )

        report["preflight"].append(entry)

        if entry["status"] == "rejected":
            report["reason"] = (
                "escape_register_query_rejected"
            )
            return report

        if entry["status"] != "ok":
            raise RuntimeError(
                "Ambiguous escape register response; "
                "dialing aborted"
            )

        values = [
            int(line.strip())
            for line in entry["response"].splitlines()
            if re.fullmatch(
                r"[0-9]{1,3}", line.strip()
            )
        ]

        if len(values) != 1:
            report["reason"] = (
                "invalid_escape_register_response"
            )
            return report

        if not 0 <= values[0] <= 255:
            report["reason"] = (
                "escape_register_out_of_range"
            )
            return report

        registers[register] = values[0]

    report["registers"] = registers

    # Only the documented standard escape character
    # is supported by this implementation.
    if registers["S2"] != 43:
        report["reason"] = (
            "unsupported_escape_character"
        )
        return report

    if registers["S12"] == 0:
        report["reason"] = (
            "zero_escape_guard_time"
        )
        return report

    report["guard_seconds"] = (
        registers["S12"] * 0.02 + 0.25
    )

    report["status"] = "ready"

    session.log(
        "[OK] Online diagnostic guard time: "
        f"{report['guard_seconds']:.3f}s"
    )

    return report


def require_carrier(port, carrier):
    if carrier(port) is not True:
        raise RuntimeError(
            "Active carrier is not confirmed"
        )


def guard_wait(port, carrier, seconds, quiet):
    deadline = time.monotonic() + seconds

    while True:
        require_carrier(port, carrier)

        if quiet and port.in_waiting:
            raise RuntimeError(
                "Unexpected pending receive data"
            )

        remaining = deadline - time.monotonic()

        if remaining <= 0:
            return

        time.sleep(min(0.05, remaining))


def read_escape_response(
    port,
    session,
    carrier,
    report,
    timeout,
):
    raw = bytearray()
    line = bytearray()

    deadline = time.monotonic() + timeout

    try:
        while time.monotonic() < deadline:
            require_carrier(port, carrier)

            byte = port.read(1)

            if not byte:
                continue

            raw.extend(byte)
            line.extend(byte)

            if len(raw) > 256:
                raise RuntimeError(
                    "Oversized escape response"
                )

            if byte != b"\n":
                continue

            value = bytes(line).strip()
            line.clear()

            if not value:
                continue

            session.log(
                value.decode(
                    "ascii",
                    errors="backslashreplace",
                )
            )

            if (
                value != b"OK"
                or bytes(raw).strip() != b"OK"
                or port.in_waiting
            ):
                raise RuntimeError(
                    "Unexpected escape response"
                )

            require_carrier(port, carrier)
            return

        raise RuntimeError(
            "Escape response timeout"
        )

    finally:
        report["escape_response"] = (
            raw.decode(
                "ascii",
                errors="backslashreplace",
            )
        )


def capture(
    port,
    session,
    carrier,
    report,
    data_success,
    timeout=5,
):
    if report["status"] != "ready":
        return report

    if not data_success:
        report["status"] = "skipped"
        report["reason"] = "roundtrip_not_verified"
        return report

    if carrier(port) is not True:
        report["status"] = "skipped"
        report["reason"] = "carrier_not_active"
        return report

    report["status"] = "failed"

    started = time.monotonic()

    session.log(
        "\n===== ONLINE ATI11 DIAGNOSTICS ====="
    )

    try:
        # The transfer has already completed, including
        # reception of every expected binary echo byte.
        # Never purge the receive buffer here.
        guard_wait(
            port,
            carrier,
            report["guard_seconds"],
            quiet=True,
        )

        session.log("> +++")

        # Until command mode is positively confirmed,
        # the escape bytes may have entered DATA.
        report["escape_attempted"] = True
        report["escape_uncertain"] = True

        require_carrier(port, carrier)

        if port.write(b"+++") != 3:
            raise RuntimeError(
                "Incomplete escape write"
            )

        guard_wait(
            port,
            carrier,
            report["guard_seconds"],
            quiet=False,
        )

        read_escape_response(
            port,
            session,
            carrier,
            report,
            timeout,
        )

        report["escape_confirmed"] = True
        report["escape_uncertain"] = False
        report["command_mode_confirmed"] = True

        entry = query(
            port,
            session,
            carrier,
            "ATI11",
            timeout=timeout,
            expected_carrier=True,
        )

        report["responses"].append(entry)

        if entry["status"] == "ok":
            report["status"] = "complete"

        else:
            report["reason"] = (
                "online_query_" + entry["status"]
            )

        # No ATO is necessary. The binary transfer
        # has ended. The caller will now drop DTR.
        # Never send additional DATA after the escape.

    except KeyboardInterrupt:
        report["status"] = "interrupted"
        report["reason"] = "user_interrupted"
        raise

    except Exception as exc:
        report["reason"] = str(exc)

        session.log(
            "[WARNING] Online diagnostics: "
            + str(exc)
        )

    finally:
        report["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        report["carrier_at_completion"] = carrier(port)

    session.log(
        "[INFO] Online diagnostic collection: "
        + report["status"]
    )

    return report
