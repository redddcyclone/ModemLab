"""Universal serial modem client for ModemLab."""

import argparse
import json
import math
import os
import re
import signal
import sys
import time
from pathlib import Path

import serial

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import load_config, dial_number
from error_control import (
    add_option, select_policy, policy_fields,
    physical_commands, observe_lines, require_match,
)
from modem_profiles import resolve_modem
from post_call_diagnostics import collect
from call_summary import report_lines
import v92_profiles as v92p
import native_controls
from online_diagnostics import prepare as prepare_online
from online_diagnostics import capture as capture_online
from lab_cli import new_bundle, archive_bundle, route_prefix
from roundtrip import transfer, parse_size, parse_rate


FAILURE_CODES = (
    "ERROR",
    "BUSY",
    "NO ANSWER",
    "NO CARRIER",
    "NO DIALTONE",
    "NO DIAL TONE",
    "+CME ERROR",
)


class ServerEnded(RuntimeError):
    """Remote server requested cancellation."""


_abort_pending = False


def request_server_abort(signum, frame):
    global _abort_pending
    _abort_pending = True


def check_server_abort():
    if _abort_pending:
        raise ServerEnded("Remote server ended")


class ModemError(RuntimeError):
    pass


def validate_command(command):
    if not isinstance(command, str):
        raise ValueError("AT command must be a string")

    if not command.upper().startswith("AT"):
        raise ValueError(
            f"Invalid AT command: {command!r}"
        )

    if any(
        ord(char) < 32 or ord(char) > 126
        for char in command
    ):
        raise ValueError(
            "AT commands must contain printable ASCII only"
        )

    return command


def command_list(commands):
    if not isinstance(commands, list):
        raise ValueError(
            "AT command sequence must be an array"
        )

    return [
        validate_command(command)
        for command in commands
    ]


def build_initialization(modem, mode):
    commands = ["ATQ0V1E0", "AT"]

    # Establish a known active configuration before applying
    # the hardware profile and explicit negotiation policy.
    if not modem.get("no_factory_reset", False):
        commands.extend(command_list(modem.get("reset_commands", [])))

    commands.extend(
        command_list(
            modem.get("init_commands", [])
        )
    )

    if mode != "auto":
        profiles = modem.get("mode_commands", {})

        if mode not in profiles:
            raise ValueError(
                f"No AT profile configured for mode {mode!r}"
            )

        selected = command_list(profiles[mode])

        if not selected:
            raise ValueError(
                f"Empty AT profile for mode {mode!r}"
            )

        commands.extend(selected)

    commands.extend(physical_commands(modem))
    qc = modem.get("client_v92_qc", "auto")
    if qc != "auto" and mode not in ("auto", "v92"):
        raise ValueError("Quick Connect selection requires auto or V.92 client mode")
    commands.extend(v92p.client_qc_commands(modem.get("profile"), qc))
    commands.extend(native_controls.at_commands(modem.get("extra_at", [])))

    # Set the required serial control behavior after
    # user-configured initialization and mode commands.
    commands.extend([
        "ATE0Q0V1",
        "AT&C1",
        "AT&D2",
        "ATS0=0",
    ])

    return commands


def validate_dial(number):
    number = str(number)

    if not re.fullmatch(
        r"[0-9*#]+", number
    ):
        raise ValueError(
            "Dial string must contain digits, * or # only"
        )

    return number


def open_serial(config, modem):
    device = modem.get("serial")

    if not device:
        raise ValueError(
            "No serial device configured for this modem"
        )

    settings = config.get("serial", {})

    read_timeout = float(
        settings.get("read_timeout", 0.1)
    )

    write_timeout = float(
        settings.get("write_timeout", 10)
    )

    if (
        not math.isfinite(read_timeout)
        or read_timeout <= 0
        or not math.isfinite(write_timeout)
        or write_timeout <= 0
    ):
        raise ValueError("Invalid serial timeouts")

    remote = str(device).lower().startswith(
        "rfc2217://"
    )

    options = {
        "baudrate": int(
            modem.get("baudrate", 115200)
        ),
        "bytesize": serial.EIGHTBITS,
        "parity": serial.PARITY_NONE,
        "stopbits": serial.STOPBITS_ONE,
        "timeout": read_timeout,
        "write_timeout": (
            None if remote else write_timeout
        ),
        "rtscts": bool(
            modem.get("rtscts", True)
        ),
        "xonxoff": False,
        "dsrdtr": False,
    }

    if os.name == "posix" and "://" not in str(device):
        options["exclusive"] = True

    port = serial.serial_for_url(
        str(device),
        do_not_open=True,
        **options,
    )

    try:
        port.dtr = True

        if not options["rtscts"]:
            port.rts = True

        port.open()

        return port

    except Exception:
        if port.is_open:
            port.close()

        raise


class ATSession:
    """Read AT responses without consuming subsequent DATA."""

    def __init__(self, port, transcript):
        self.port = port
        self.transcript = transcript
        self.response_lines = []

    def log(self, message):
        print(message, flush=True)

        self.transcript.write(message + "\n")
        self.transcript.flush()

    def command(
        self,
        command,
        timeout=5,
        connect=False,
    ):
        check_server_abort()
        validate_command(command)

        self.response_lines = []

        self.log(f"> {command}")

        wire = command.encode("ascii") + b"\r"

        written = self.port.write(wire)

        if written != len(wire):
            raise ModemError(
                "Incomplete AT command write"
            )

        deadline = time.monotonic() + timeout
        buffer = bytearray()

        while time.monotonic() < deadline:
            check_server_abort()
            byte = self.port.read(1)

            if not byte:
                continue

            buffer.extend(byte)

            if len(buffer) > 16384:
                raise ModemError(
                    "AT response exceeded maximum length"
                )

            # A conventional verbose modem response
            # ends with CR/LF. Consume that delimiter,
            # but never read beyond CONNECT.
            if byte != b"\n":
                continue

            line = buffer.decode(
                "ascii",
                errors="replace",
            ).strip()

            buffer.clear()

            if not line:
                continue

            self.log(line)
            self.response_lines.append(line)

            upper = line.upper()

            if connect and re.match(
                r"^CONNECT(?:\s|/|$)", upper
            ):
                return line

            if not connect and upper == "OK":
                return line

            if any(
                upper == code
                or upper.startswith(code + " ")
                or upper.startswith(code + ":")
                for code in FAILURE_CODES
            ):
                raise ModemError(line)

        raise ModemError(
            f"AT response timeout: {command}"
        )


def carrier_state(port):
    try:
        return bool(port.cd)
    except (OSError, serial.SerialException):
        return None


def wait_carrier(port, expected, timeout):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        state = carrier_state(port)

        if state is expected:
            return True

        if state is None:
            return False

        time.sleep(0.05)

    return False


def drop_dtr(port, session, result):
    result["hangup_method"] = "dtr"

    session.log("> DTR OFF")

    try:
        port.dtr = False
        result["hangup_requested"] = True

    except Exception as exc:
        result["hangup_error"] = str(exc)
        return

    if result.get("server_abort_requested"):
        time.sleep(1)

    if result.get("carrier_observed"):
        result["hangup_confirmed"] = wait_carrier(
            port, False, 10
        )
    else:
        result["hangup_confirmed"] = False

    result["carrier_after_hangup"] = (
        carrier_state(port)
    )

    # Leave DTR low until the serial session closes.
    time.sleep(0.5)


def execute_session(
    port,
    modem,
    number,
    mode,
    transcript,
    size,
    rate,
    timeout,
    handshake,
    window,
    idle_timeout,
    seed,
):
    global _abort_pending

    session = ATSession(port, transcript)

    result = {
        "dial_number": number,
        **policy_fields(
            modem.get("error_control_policy", "auto")
        ),
        "dial_attempted": False,
        "online_diagnostics": {
            "status": "skipped",
            "reason": "not_prepared",
            "escape_uncertain": False,
        },
        "mode_requested": mode,
        "connected": False,
        "carrier_observed": False,
        "data_success": False,
        "hangup_requested": False,
        "hangup_confirmed": False,
        "success": False,
    }

    started = time.monotonic()
    dial_started = None

    try:
        commands = build_initialization(
            modem, mode
        )

        number = validate_dial(number)

        # Clear stale responses before initialization.
        # Never purge the receive buffer after CONNECT.
        port.reset_input_buffer()

        for command in commands:
            session.command(command)

        result["error_control_applied"] = (
            result["error_control_requested"] != "auto"
        )

        result["error_control_commands"] = (
            physical_commands(modem)
        )

        result["online_diagnostics"] = prepare_online(
            port,
            session,
            modem,
            carrier_state,
        )

        session.log("\n===== DIALING =====")

        result["dial_attempted"] = True
        dial_started = time.monotonic()

        result["connect"] = session.command(
            "ATD" + number,
            timeout=handshake,
            connect=True,
        )

        result["caller_connect_seconds"] = round(time.monotonic() - dial_started, 3)
        result["connected"] = True
        result["connect_reports"] = report_lines(session.response_lines)

        observe_lines(
            result, session.response_lines
        )

        # With &C1, DCD should track the carrier.
        result["carrier_observed"] = wait_carrier(
            port, True, 2
        )

        if not result["carrier_observed"]:
            session.log(
                "[WARNING] DCD was not observed"
            )

        require_match(result)

        session.log(
            "\n===== BINARY ROUNDTRIP ====="
        )

        def progress(state):
            session.log(
                f"TX={state['sent_bytes']} "
                f"RX={state['received_bytes']} "
                f"verified={state['verified_bytes']}"
                f"/{size}"
            )

        result["roundtrip"] = transfer(
            port,
            size,
            rate_bps=rate,
            window=window,
            idle_timeout=idle_timeout,
            timeout=timeout,
            seed=seed,
            progress=progress,
            cancelled=lambda: _abort_pending,
        )

        check_server_abort()

        result["data_success"] = (
            result["roundtrip"]["success"]
        )

        capture_online(
            port,
            session,
            carrier_state,
            result["online_diagnostics"],
            result["data_success"],
        )

    except KeyboardInterrupt:
        result["interrupted"] = True

        session.log("\n[INFO] Interrupted")

    except Exception as exc:
        result["error"] = str(exc)

        session.log(f"[ERROR] {exc}")

    finally:
        if dial_started is not None and not result["connected"]:
            result["dial_failure_seconds"] = round(time.monotonic() - dial_started, 3)
        if _abort_pending and not result.get("interrupted"):
            result["server_abort_requested"] = True
            result["data_success"] = False
            result.setdefault("error", "Remote server ended")
            session.log("[INFO] Remote server ended; dropping DTR")

            if carrier_state(port) is True:
                result["carrier_observed"] = True

        _abort_pending = False

        if result["online_diagnostics"]["status"] == "ready":
            result["online_diagnostics"].update({
                "status": "skipped",
                "reason": "roundtrip_not_completed",
            })

        drop_dtr(port, session, result)

        try:
            result["diagnostics"] = collect(
                port,
                session,
                modem,
                result,
                carrier_state,
            )

        except KeyboardInterrupt:
            result["interrupted"] = True

            result["diagnostics"] = {
                "status": "interrupted",
            }

        except Exception as exc:
            result["diagnostics"] = {
                "status": "failed",
                "reason": str(exc),
            }

            session.log(
                "[WARNING] Diagnostics: " + str(exc)
            )

        result["success"] = (
            result["data_success"]
            and result["hangup_confirmed"]
            and not result["online_diagnostics"].get(
                "escape_uncertain", False
            )
            and not result.get("interrupted", False)
            and "error" not in result
            and "hangup_error" not in result
        )

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

    return result


def run(args):
    config = load_config()

    if args.modem not in config.get("modems", {}):
        raise ValueError(
            f"Unknown modem: {args.modem}"
        )

    if args.server not in config.get("servers", {}):
        raise ValueError(
            f"Unknown server: {args.server}"
        )

    if not re.fullmatch(
        r"[A-Za-z0-9_.-]+", args.modem
    ):
        raise ValueError("Invalid modem identifier")

    raw_modem = dict(config["modems"][args.modem])

    if getattr(args, "online_diagnostics", False):
        raw_modem["online_diagnostics"] = True

    modem = resolve_modem(raw_modem)
    modem["no_factory_reset"] = getattr(args, "no_factory_reset", False)
    modem["client_v92_qc"] = getattr(args, "client_v92_qc", "auto")
    modem["extra_at"] = native_controls.at_commands(getattr(args, "client_at", []))

    modem["error_control_policy"] = select_policy(
        config, args.error_control
    )

    server = config["servers"][args.server]

    settings = config.get("testing", {})

    number = validate_dial(
        dial_number(config, args.server, args.dial)
    )

    size = parse_size(
        args.size
        if args.size is not None
        else settings.get(
            "roundtrip_bytes", 65536
        )
    )

    rate = parse_rate(
        args.rate
        if args.rate is not None
        else settings.get(
            "roundtrip_rate_bps", 0
        )
    )

    handshake = float(
        args.handshake_timeout
        if args.handshake_timeout is not None
        else settings.get(
            "handshake_timeout", 90
        )
    )

    timeout = float(
        args.timeout
        if args.timeout is not None
        else settings.get(
            "data_timeout", 3600
        )
    )

    for value in (
        handshake, timeout, args.idle_timeout,
    ):
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Invalid timeout")

    if args.window <= 0:
        raise ValueError("Invalid transfer window")

    # Validate everything before opening a physical modem.
    build_initialization(modem, args.mode)

    if not modem.get("serial"):
        raise ValueError(
            f"No serial device configured for {args.modem}"
        )

    directory = new_bundle(
        config,
        "serial-client-" + route_prefix(args.modem, args.server),
    )

    result = {
        "client": args.modem,
        "model": modem.get(
            "model", args.modem
        ),
        "server": args.server,
        "profile": modem["profile"],
        "no_factory_reset": modem["no_factory_reset"],
        "client_v92_qc": modem["client_v92_qc"],
        "initialization_commands": build_initialization(
            modem, args.mode
        ),
        "baudrate": modem.get(
            "baudrate", 115200
        ),
        "rtscts": modem.get(
            "rtscts", True
        ),
        "mode_requested": args.mode,
        "requested_bytes": size,
        "requested_rate_bps": rate,
        "success": False,
    }

    port = None

    try:
        print(
            f"Modem: {result['model']}",
            flush=True,
        )

        print(
            f"Server: {args.server}",
            flush=True,
        )

        print(
            f"Dial: {number}",
            flush=True,
        )

        port = open_serial(config, modem)

        with (directory / "serial.log").open(
            "w", encoding="utf-8"
        ) as transcript:
            result.update(
                execute_session(
                    port,
                    modem,
                    number,
                    args.mode,
                    transcript,
                    size,
                    rate,
                    timeout,
                    handshake,
                    args.window,
                    args.idle_timeout,
                    args.seed,
                )
            )

    except KeyboardInterrupt:
        result["interrupted"] = True

    except Exception as exc:
        result["error"] = str(exc)

        print(
            f"[ERROR] {exc}",
            flush=True,
        )

    finally:
        if port is not None:
            try:
                if port.is_open:
                    port.dtr = False
                    port.close()

            except Exception as exc:
                result["close_error"] = str(exc)
                result["success"] = False

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\n===== CLIENT RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    return (
        0 if result["success"] and archived == 0
        else 1
    )


def main():
    signal.signal(signal.SIGUSR1, request_server_abort)

    parser = argparse.ArgumentParser(
        description="ModemLab physical serial modem client"
    )

    parser.add_argument("modem")
    parser.add_argument("server")

    parser.add_argument("--mode", default="auto")

    parser.add_argument(
        "--online-diagnostics",
        action="store_true",
        help="Collect Agere ATI11 before carrier loss",
    )
    parser.add_argument("--dial")
    parser.add_argument("--size", type=parse_size)
    parser.add_argument("--rate", type=parse_rate)
    parser.add_argument("--timeout", type=float)

    parser.add_argument(
        "--handshake-timeout", type=float
    )

    parser.add_argument(
        "--idle-timeout", type=float, default=30
    )

    parser.add_argument(
        "--window", type=int, default=4096
    )

    parser.add_argument(
        "--seed", type=int, default=2026
    )

    add_option(parser)
    v92p.add_client_options(parser)
    native_controls.add_client_at(parser)

    args = parser.parse_args()

    try:
        return run(args)

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
