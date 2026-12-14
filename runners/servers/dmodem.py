"""D-Modem SIP server with a binary echo service."""

import argparse
import json
import os
import pwd
import random
import re
import stat
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import serial

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "common"),
)

from configuration import ROOT, load_config, project_path
from isdn_profiles import (
    ISDN_PROFILES, validate_isdn_policy,
    configure_isdn, verify_isdn_connect, validate_auto_rate,
    add_option as add_isdn_option,
)
from etc_profiles import (
    add_etc_option, validate_etc, factory_command,
    configure_etc, verify_etc_connect, observe_etc,
)
import v92_profiles as v92p
from qualification import direct_environment
import srtp_policy
import sip_audio
from mnp10 import (
    add_mnp10_option, validate_mnp10,
    configure_mnp10, observe_mnp10,
)
from compression import (
    add_compression_option,
    validate_compression,
    configure_compression,
    verify_compression,
)
from error_control import (
    add_option, select_policy, policy_fields,
    configure_at, observe_lines, require_match,
    validate_server_policy,
)
from lab_cli import new_bundle, archive_bundle
import ppp_server
import dte_service
import native_controls
from call_summary import enable_reporting, report_lines
from packet_capture import PacketCapture
from live_log import LiveLog, live_log_enabled, dmodem_visible


MODES = {
    "v90": "90",
    "v91": "91",
    **{mode: "CLEAR" for mode in ISDN_PROFILES},
    "v92": "92",
    "v34": "34",
    "v34-aux": "34,0",
    "v21": "V21",
    "b103": "B103,0",
    "b212": "B212,0",
    "v23c": "V23C,0",
    "v22bis": "V22B",
    "v22-1200": "V22,0,1200,1200",
    "v32": "32",
    "v32bis": "132",
    "v32terbo": "232",
    "zyx": "ZYX",
    "vcvm": "VCVM",
    "v61": "V61",
    "v70": "34,1",
    "hst": "HST",
    "v26ter": "V26T",
    "v26bis": "V26B",
    "vfc": "VFC,0",
    "pep": "PEP,0",
    "v29-fastpos": "V29FP,0,4800,9600",
    "v22-fast": "V22,0,1200,1200",
    "v22bis-fast": "V22B,0",
    "b212-fast": "B212,0",
    "x2": "X2",
    "x2-symm": "X2",
    "varc": "VARC",
    "varc-qam": "VARCQ",
    "varc-pcm": "VARCP",
    "k56": "56",
}


def allocate_device():
    for _ in range(100):
        number = random.randint(1000, 9999)
        device = Path(f"/dev/ttyDM{number}")

        if not os.path.lexists(device):
            return f"modemlab{number}", device

    raise RuntimeError("No free D-Modem PTY name")


def read_line(port, deadline, *, complete_crlf=False):
    """Read one AT response without consuming binary DATA."""
    buffer = bytearray()

    while time.monotonic() < deadline:
        data = port.read(1)

        if not data:
            continue

        if data in (b"\r", b"\n"):
            # D-Modem emits CRLF. Returning at CR leaves
            # LF pending in the same PTY used for DATA.
            if complete_crlf and data == b"\r":
                continue

            if buffer:
                return buffer.decode(
                    "ascii", errors="replace"
                ).strip()

        else:
            buffer.extend(data)

    if buffer:
        raise RuntimeError(
            f"Incomplete AT response: {buffer!r}"
        )

    return None


def at_command(port, command, transcript, timeout=5):
    print(f"> {command}", flush=True)
    transcript.write(f"> {command}\n")
    transcript.flush()

    port.write(command.encode("ascii") + b"\r")

    responses = []

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        line = read_line(port, deadline)

        if line is None:
            break

        print(line, flush=True)
        transcript.write(line + "\n")
        transcript.flush()

        responses.append(line)

        if line == "OK":
            return responses

        if line in (
            "ERROR", "NO CARRIER",
            "BUSY", "NO ANSWER",
        ):
            raise RuntimeError(
                f"{command}: {line}"
            )

    raise RuntimeError(f"{command}: timeout")


def wait_device(process, device, timeout=15, backend="D-Modem"):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"{backend} stopped before creating PTY (rc={process.poll()})"
            )

        if device.exists():
            return

        time.sleep(0.1)

    raise RuntimeError("PTY startup timeout")



def wait_native_pty(process, log, modem_name, timeout=15):
    """Discover the real PTY announced by dmodemd."""

    pattern = re.compile(
        r"(?m)^modem `"
        + re.escape(modem_name)
        + r"' created\. TTY is `(/dev/pts/[0-9]+)'$"
    )

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                "D-Modem exited before announcing its PTY"
            )

        if log.is_file():
            text = log.read_text(errors="replace")
            matches = pattern.findall(text)

            if matches:
                device = Path(matches[-1])

                try:
                    info = device.lstat()
                except FileNotFoundError:
                    time.sleep(0.05)
                    continue

                if not stat.S_ISCHR(info.st_mode):
                    raise RuntimeError(
                        "Announced PTY is not a character device"
                    )

                if info.st_uid != os.geteuid():
                    raise RuntimeError(
                        "Announced PTY belongs to another user"
                    )

                if stat.S_IMODE(info.st_mode) != 0o600:
                    raise RuntimeError(
                        "Announced PTY does not have private permissions"
                    )

                if process.poll() is not None:
                    raise RuntimeError(
                        "D-Modem exited during PTY discovery"
                    )

                return device

        time.sleep(0.05)

    raise RuntimeError(
        "Timeout waiting for native D-Modem PTY"
    )


def udp_available(port):
    import socket

    with socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sock:
        try:
            sock.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def free_udp_port():
    import socket

    with socket.socket(
        socket.AF_INET, socket.SOCK_DGRAM
    ) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop_process(process):
    if process is None:
        return

    if process.poll() is not None:
        return

    process.send_signal(signal.SIGTERM)

    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def wait_connection(
    port, process, seconds, transcript, result=None,
    *, complete_crlf=False,
):
    responses = []
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("D-Modem stopped")

        line = read_line(
            port,
            min(deadline, time.monotonic() + 1),
            complete_crlf=complete_crlf,
        )

        if not line:
            continue

        print(line, flush=True)
        transcript.write(line + "\n")
        transcript.flush()

        if line == "RING":
            print("> ATA", flush=True)
            transcript.write("> ATA\n")
            transcript.flush()
            port.write(b"ATA\r")

        elif report_lines([line]):
            responses.append(line)

        elif line.startswith("CONNECT"):
            if result is not None:
                result["connect_reports"] = report_lines(responses)
                observe_lines(
                    result, responses + [line]
                )

            return line

        elif line in (
            "NO CARRIER", "NO ANSWER",
            "BUSY", "ERROR",
        ):
            raise RuntimeError(line)

    raise RuntimeError("Call timeout")


def echo_data(port, process, hold, result):
    started = time.monotonic()
    last_report = started

    print("\n[OK] Binary echo active", flush=True)

    while time.monotonic() - started < hold:
        if process.poll() is not None:
            raise RuntimeError("D-Modem stopped")

        data = port.read(
            min(port.in_waiting or 1, 4096)
        )

        if data:
            result["rx_bytes"] += len(data)

            written = port.write(data)
            result["tx_bytes"] += written

            if written != len(data):
                raise RuntimeError("Incomplete echo write")

        now = time.monotonic()

        if now - last_report >= 5:
            print(
                f"RX={result['rx_bytes']} bytes "
                f"TX={result['tx_bytes']} bytes",
                flush=True,
            )
            last_report = now

    result["data_seconds"] = round(
        time.monotonic() - started, 3
    )



def echo_bounded_data(port, process, hold, result, expected):
    """Echo exactly the requested payload, then read NO CARRIER."""

    terminal = b"\r\nNO CARRIER\r\n"
    trailer = bytearray()
    started = time.monotonic()
    last_report = started

    result["hangup_observed"] = False
    result["terminal_bytes_hex"] = ""
    result["pty_rx_bytes"] = 0
    result["data_end_reason"] = "hold_timeout"

    print(
        f"\n[OK] Bounded binary echo active: {expected} bytes",
        flush=True,
    )

    try:
        while time.monotonic() - started < hold:
            if process.poll() is not None:
                raise RuntimeError(
                    "D-Modem stopped before completed hangup"
                )

            remaining = expected - result["rx_bytes"]

            if remaining > 0:
                count = min(
                    port.in_waiting or 1,
                    4096,
                    remaining,
                )

                data = port.read(count)

                if data:
                    result["pty_rx_bytes"] += len(data)
                    result["rx_bytes"] += len(data)

                    written = port.write(data)
                    result["tx_bytes"] += written

                    if written != len(data):
                        raise RuntimeError(
                            "Incomplete echo write"
                        )

                    if result["rx_bytes"] == expected:
                        print(
                            "[OK] Requested payload echoed; "
                            "waiting for NO CARRIER",
                            flush=True,
                        )

            else:
                count = min(
                    port.in_waiting or 1,
                    len(terminal) - len(trailer),
                )

                data = port.read(count)

                if data:
                    trailer.extend(data)
                    result["pty_rx_bytes"] += len(data)

                    result["terminal_bytes_hex"] = (
                        trailer.hex()
                    )

                    if not terminal.startswith(trailer):
                        result["data_end_reason"] = (
                            "unexpected_terminal_data"
                        )

                        raise RuntimeError(
                            "Unexpected bytes after payload: "
                            + trailer.hex()
                        )

                    if trailer == terminal:
                        result["hangup_observed"] = True
                        result["data_end_reason"] = (
                            "no_carrier"
                        )

                        print(
                            "[OK] NO CARRIER received "
                            "after complete payload",
                            flush=True,
                        )

                        return

            now = time.monotonic()

            if now - last_report >= 5:
                print(
                    f"RX={result['rx_bytes']} bytes "
                    f"TX={result['tx_bytes']} bytes",
                    flush=True,
                )

                last_report = now

        raise RuntimeError(
            "Timeout before completed payload and hangup"
        )

    finally:
        result["data_seconds"] = round(
            time.monotonic() - started, 3
        )


def run(args):
    privileged = os.geteuid() == 0

    config = load_config()

    args.error_control = validate_server_policy(
        "dmodem",
        select_policy(config, args.error_control),
        args.mode,
    )

    server = config["servers"]["dmodem"]

    compression = getattr(args, "compression", "auto")
    mnp10 = validate_mnp10(
        getattr(args, "mnp10", "off"),
        "dmodem", "dmodem", args.mode,
        args.error_control, compression,
    )

    etc = validate_etc(
        getattr(args, "etc", "off"),
        "dmodem", "dmodem", args.mode,
        args.error_control, compression, mnp10,
    )

    if etc != "off" and args.smoke:
        raise ValueError("ETC requires a data call")

    training = v92p.validate(
        getattr(args, "v92_training", "auto"),
        "dmodem", "dmodem", args.mode,
        args.error_control, compression, mnp10, etc,
    )

    answer_training = v92p.answer_training("dmodem", args.mode, getattr(args, "v92_answer_training", "auto"))
    if answer_training != "auto" and (training != "auto" or args.smoke):
        raise ValueError("Answerer training cannot be combined with strict training or smoke")

    srtp = srtp_policy.validate(
        getattr(args, "srtp", False),
        "dmodem", "dmodem", args.mode, args.error_control,
    )

    if getattr(args, "sip_law", None) is not None or getattr(args, "sip_ptime", None) is not None:
        raise ValueError("Select G.711/ptime through a direct call involving BinModem")

    media = srtp_policy.media_options(
        args, "dmodem", "dmodem", args.mode, args.error_control
    )

    if (srtp or media) and (
        not server.get("direct_sip", False)
        or args.smoke
        or args.expected_bytes is None
    ):
        raise ValueError("SRTP requires a bounded direct SIP call")

    if training != "auto" and (
        not server.get("direct_sip", False)
        or args.smoke
        or args.expected_bytes is None
    ):
        raise ValueError("V.92 training requires bounded direct SIP")

    if mnp10 != "off" and args.smoke:
        raise ValueError("MNP10 requires a data call")

    validate_compression(
        compression, "dmodem", "dmodem",
        args.mode, args.error_control,
    )

    if compression != "auto" and args.smoke:
        raise ValueError("Explicit compression requires a data call")
    strict_pair = bool(server.get("direct_sip", False))
    extra_at = native_controls.at_commands(getattr(args, "answer_at", []))
    extra_dsp = native_controls.dsp_environment(getattr(args, "answer_dsp", []), "dmodem")

    if getattr(args, "isdn_auto_rate", False):
        validate_auto_rate(True, args.mode, "dmodem", "dmodem")
        if not server.get("direct_sip", False) or args.smoke:
            raise ValueError("Automatic V.110 rate detection requires a bounded direct SIP call")

    if args.mode in ISDN_PROFILES:
        if not server.get("direct_sip", False):
            raise ValueError(
                "ISDN profiles currently require direct SIP"
            )

        validate_isdn_policy(args.mode, args.error_control)

    if args.mode == "v34-aux" and (args.smoke or args.expected_bytes is None or
            not server.get("direct_sip") or server.get("listen_address") != "127.0.0.1" or
            server.get("accept_from") != "127.0.0.1" or args.error_control != "auto"):
        raise ValueError("V.34 auxiliary PRBS requires a bounded localhost self-pair with automatic EC")

    repository = project_path(server["repository"])
    binary = repository / "build/dmodemd/dmodemd"

    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise RuntimeError(
            "D-Modem binary unavailable; "
            "run ./lab build dmodem"
        )

    port_number = (
        free_udp_port()
        if args.smoke
        else int(server["sip_port"])
    )

    if not udp_available(port_number):
        raise RuntimeError(
            f"SIP UDP port occupied: {port_number}"
        )

    revision = subprocess.check_output(
        [
            "git", "-C", str(repository),
            "rev-parse", "HEAD",
        ],
        text=True,
    ).strip()

    name, device = allocate_device()

    # dmodemd drops privileges after startup.
    # Its writable runtime must be accessible to nobody.
    nobody = (
        pwd.getpwnam("nobody")
        if privileged else None
    )

    directory = new_bundle(
        config, f"dmodem-{args.mode}"
    )

    work = None
    process = None
    port = None
    status = 1

    packet_capture = PacketCapture(
        config,
        directory,
        server="dmodem",
        smoke=args.smoke,
        loopback=args.smoke,
        include_tcp=any(v == "SIP_TCP=yes" or v == "SIP_T38=tcp" for v in getattr(args, "answer_sip", [])),
    )

    result = {
        "server": "dmodem",
        **policy_fields(args.error_control),
        "revision": revision,
        "mode_requested": args.mode,
        "extension": server["extension"],
        "sip_port": port_number,
        "pty": str(device) if privileged else None,
        "privileged_startup": privileged,
        "pty_discovery": (
            "device_link" if privileged
            else "native_pty"
        ),
        "smoke_test": args.smoke,
        "expected_bytes": args.expected_bytes,
        "sip_socket_observed": False,
        "at_ready": False,
        "rx_bytes": 0,
        "tx_bytes": 0,
        "success": False,
        "interrupted": False,
    }

    started = time.monotonic()

    live = LiveLog(
        directory / "server.log",
        enabled=live_log_enabled(default=not args.smoke),
        line_filter=(
            None
            if os.environ.get("MODEMLAB_DMODEM_RAW_LOG") == "1"
            else dmodem_visible
        ),
    )

    live.start()

    try:
        packet_capture.start()

        work = Path(tempfile.mkdtemp(
            prefix="modemlab-dmodem-"
        ))

        if privileged:
            os.chown(
                work, nobody.pw_uid, nobody.pw_gid
            )

        env = os.environ.copy()

        if server.get("direct_sip", False):
            env = direct_environment(env)
            env["SIP_SRTP"] = "require" if srtp else "no"

        if answer_training != "auto":
            result["v92_answer_training_requested"] = answer_training
            result["v92_environment"] = v92p.configure(answer_training, "answerer", env)
        if training != "auto":
            result["v92_environment"] = v92p.configure(
                training, "answerer", env
            )

        env.update({
            "SIP_LOGIN": "anonymous",
            "SIP_PORT": str(port_number),
            "SIP_TCP": "no",
            "SIP_RED": "no",
            "SIP_T38": "no",
            "SIP_LOG_LEVEL": "4",
            "SIP_ACCEPT_FROM": (
                "127.0.0.1"
                if args.smoke
                else str(
                    server.get(
                        "accept_from",
                        config["asterisk"]["host"],
                    )
                )
            ),
            "DMODEM_NVRAM": "none",
        })

        env.update(media)
        if args.mode == "v34-aux":
            env["DSP_V34_AUX"] = "2"
        result["sip_media_environment"] = media
        env.update(extra_dsp)
        extra_sip = native_controls.sip_environment(getattr(args, "answer_sip", []), "dmodem")
        env.update(extra_sip)
        result["native_sip_overrides"] = extra_sip
        result["native_dsp_overrides"] = extra_dsp

        env.pop("DMODEM_REC", None)
        env.pop("SIP_LISTEN_ADDR", None)

        bind_address = (
            "127.0.0.1"
            if args.smoke
            else server.get("listen_address")
        )

        if bind_address:
            env["SIP_LISTEN_ADDR"] = str(bind_address)

        if config.get("capture", {}).get("audio", True):
            env["DMODEM_REC"] = str(work / "audio")

        command = [
            str(binary),
            "-L",
            "-d9",
            "--nvram", "none",
            "--perm", "0600",
        ]

        if not privileged:
            # No group change or realtime privileges needed.
            # The upstream may fail to create its /dev link;
            # its actual PTY remains usable.
            command.extend([
                "--group", "",
                "--nortpriority",
            ])

        command.append(name)

        print(f"D-Modem: {args.mode}")
        print(f"Revision: {revision[:12]}")
        print(f"SIP UDP: {port_number}")
        print(
            "Startup: "
            + ("privileged" if privileged else "unprivileged"),
            flush=True,
        )

        with (directory / "server.log").open("wb") as log:
            with (directory / "serial.log").open(
                "w", encoding="utf-8"
            ) as transcript:

                process = subprocess.Popen(
                    command,
                    env=env,
                    cwd=str(work),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )

                if privileged:
                    wait_device(process, device)
                else:
                    device = wait_native_pty(
                        process,
                        directory / "server.log",
                        name,
                    )

                result["pty"] = str(device)

                print(f"PTY: {device}", flush=True)

                port = serial.Serial(
                    str(device),
                    baudrate=115200,
                    timeout=0.1,
                    write_timeout=10,
                    rtscts=False,
                    xonxoff=False,
                )

                port.reset_input_buffer()

                if etc != "off":
                    at_command(port, "AT", transcript)
                    at_command(
                        port,
                        factory_command(etc, "answerer"),
                        transcript,
                    )

                for command in (
                    "AT",
                    "ATE0Q0V1",
                    "ATX3",
                    f"AT+MS={MODES[args.mode]}",
                    "ATS0=0",
                ):
                    at_command(
                        port, command, transcript
                    )

                enable_reporting(lambda command: at_command(port, command, transcript))
                if dte_service.enabled(args):
                    at_command(port, "ATS2=255", transcript)

                if args.mode == "v34-aux":
                    at_command(port, "AT*S1", transcript)

                if args.mode in ("v90", "v92", "x2-symm"):
                    at_command(
                        port, "ATS117=1", transcript,
                    )

                    lines = at_command(
                        port, "ATS117?", transcript,
                    )

                    values = [
                        int(line.strip())
                        for line in lines
                        if line.strip().isdigit()
                    ]

                    if values != [1]:
                        raise RuntimeError(
                            "PCM digital role S117 readback mismatch"
                        )

                    result["pcm_role_s117"] = 1

                    print(
                        "[PASS] PCM digital role S117=1 verified",
                        flush=True,
                    )

                if args.mode in (
                    "v22-fast", "v22bis-fast", "b212-fast",
                ):
                    at_command(
                        port, "ATS49=1", transcript,
                    )

                    lines = at_command(
                        port, "ATS49?", transcript,
                    )

                    values = [
                        int(line.strip())
                        for line in lines
                        if line.strip().isdigit()
                    ]

                    if values != [1]:
                        raise RuntimeError(
                            "FastConnect S49 readback mismatch"
                        )

                    result["fast_connect_s49"] = 1

                    print(
                        "[PASS] FastConnect S49=1 verified",
                        flush=True,
                    )

                if args.mode in ISDN_PROFILES:
                    result["isdn_profile"] = configure_isdn(
                        args.mode,
                        lambda text: at_command(
                            port, text, transcript
                        ),
                        auto_rate=args.isdn_auto_rate,
                    )

                    result["clear_b2"] = result["isdn_profile"]["b2"]

                if args.mode == "v70":
                    at_command(
                        port,
                        "AT+A8E=1,1,,1+DSVD=1",
                        transcript,
                    )

                    for query, expected in (
                        ("AT+A8E?", "+A8E:1,1,0,1"),
                        ("AT+DSVD?", "+DSVD:1"),
                    ):
                        lines = at_command(
                            port, query, transcript,
                        )

                        values = [
                            "".join(line.split()).upper()
                            for line in lines
                        ]

                        if values.count(expected) != 1:
                            raise RuntimeError(
                                "DSVD readback mismatch: "
                                + query
                            )

                    result["dsvd_configured"] = True

                    print(
                        "[PASS] DSVD configuration verified",
                        flush=True,
                    )

                configure_at(
                    lambda command: at_command(
                        port, command, transcript
                    ),
                    args.error_control,
                    result,
                )

                if compression != "auto":
                    result["compression_configuration"] = (
                        configure_compression(
                            compression,
                            lambda text: at_command(
                                port, text, transcript
                            ),
                            policy=args.error_control,
                            role="answerer",
                        )
                    )

                if mnp10 != "off":
                    result["mnp10_configuration"] = configure_mnp10(
                        mnp10,
                        lambda text: at_command(
                            port, text, transcript
                        ),
                    )

                if etc != "off":
                    result["etc_configuration"] = configure_etc(
                        etc, "answerer",
                        lambda text: at_command(
                            port, text, transcript
                        ),
                    )
                result["answer_at"] = extra_at
                for text in extra_at:
                    at_command(port, text, transcript)

                result["at_ready"] = True

                deadline = time.monotonic() + 5

                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            "D-Modem exited during startup"
                        )

                    if not udp_available(port_number):
                        result["sip_socket_observed"] = True
                        break

                    time.sleep(0.1)

                if not result["sip_socket_observed"]:
                    raise RuntimeError(
                        "SIP socket not observed"
                    )

                print(
                    "\n[OK] PTY and SIP ready",
                    flush=True,
                )

                if args.smoke:
                    result["success"] = True
                    status = 0

                else:
                    print(
                        "Waiting for a call on extension "
                        f"{server['extension']}...",
                        flush=True,
                    )

                    result["connect"] = wait_connection(
                        port,
                        process,
                        args.seconds,
                        transcript,
                        result,
                        complete_crlf=True,
                    )

                    if args.mode in ISDN_PROFILES:
                        verify_isdn_connect(
                            args.mode, result["connect"]
                        )

                    if etc != "off":
                        try:
                            result["etc_connect"] = verify_etc_connect(etc, result["connect"])
                        except RuntimeError as exc:
                            if strict_pair:
                                raise
                            result["etc_connect"] = {"verified": False, "reason": str(exc)}

                    result["connected"] = True
                    require_match(result)

                    if compression != "auto":
                        try:
                            result["compression"] = verify_compression(compression, result["connect"], args.error_control)
                        except RuntimeError as exc:
                            if strict_pair:
                                raise
                            result["compression"] = {"requested": compression, "verified": False, "reason": str(exc)}

                    if dte_service.enabled(args):
                        session = dte_service.session(args, directory)
                        result[dte_service.result_key(args)] = session.serve_serial(port, process, args.hold)
                        if result[dte_service.result_key(args)]["end_reason"] == "interrupted":
                            result["interrupted"] = True
                    elif args.expected_bytes is None:
                        echo_data(
                            port, process,
                            args.hold, result,
                        )
                    else:
                        echo_bounded_data(
                            port, process,
                            args.hold, result,
                            args.expected_bytes,
                        )

                    result["success"] = result[dte_service.result_key(args)]["success"] if dte_service.enabled(args) else True
                    status = 0 if result["success"] else 1

    except KeyboardInterrupt:
        result["interrupted"] = True
        print("\n[INFO] Interrupted", flush=True)

    except Exception as exc:
        result["error"] = str(exc)
        print(f"[ERROR] {exc}", flush=True)

    finally:
        if port is not None:
            try:
                port.close()
            except Exception as exc:
                result["close_error"] = str(exc)

        try:
            stop_process(process)
        finally:
            live.stop()

        if server.get("direct_sip", False) and (directory / "server.log").is_file():
            result["sip_audio"] = sip_audio.observe_dmodem(
                (directory / "server.log").read_text(errors="replace")
            )

        if args.mode == "v34-aux":
            from v34_aux import observe
            path = directory / "server.log"
            result["v34_aux"] = observe(result.get("connect"), path.read_text(errors="replace") if path.is_file() else "")
            if not result["v34_aux"]["verified"]:
                result["v34_aux_error"] = "Missing error-free native V.34 auxiliary PRBS evidence"
                result["success"] = False
                status = 1

        if media.get("SIP_L16") == "yes" and result.get("success"):
            result["l16"] = srtp_policy.observe_l16(
                (directory / "server.log").read_text(errors="replace")
            )
            if not result["l16"]["verified"]:
                result["l16_error"] = "Native L16 media evidence missing"
                result["success"] = False
                status = 1

        if "SIP_RED" in media and result.get("success"):
            result["red"] = srtp_policy.observe_red(
                (directory / "server.log").read_text(errors="replace")
            )
            if not result["red"]["verified"]:
                result["red_error"] = "Native RED evidence missing"
                result["success"] = False
                status = 1

        if srtp and result.get("success"):
            try:
                result["srtp"] = srtp_policy.observe(
                    (directory / "server.log").read_text(
                        errors="replace"
                    )
                )
                if not result["srtp"]["verified"]:
                    raise RuntimeError("Native SRTP evidence missing")
            except Exception as exc:
                result["srtp_error"] = str(exc)
                result["success"] = False
                status = 1

        if training != "auto" and result.get("success"):
            try:
                result["v92_training"] = v92p.observe(
                    training, "answerer",
                    (directory / "server.log").read_text(
                        errors="replace"
                    ),
                )
                if not result["v92_training"]["verified"]:
                    raise RuntimeError("Missing V.92 training evidence")
            except Exception as exc:
                result["v92_training_error"] = str(exc)
                result["success"] = False
                status = 1

        if etc != "off" and result.get("success"):
            try:
                result["etc"] = observe_etc(
                    etc, "answerer",
                    (directory / "server.log").read_text(
                        errors="replace"
                    ),
                )

                if strict_pair and not result["etc"]["verified"]:
                    raise RuntimeError("Missing native ETC evidence")

            except Exception as exc:
                result["etc_error"] = str(exc)
                result["success"] = False
                status = 1

        if mnp10 != "off" and result.get("success"):
            try:
                result["mnp10"] = observe_mnp10(
                    mnp10,
                    (directory / "server.log").read_text(errors="replace"),
                )

                if strict_pair and not result["mnp10"]["verified"]:
                    raise RuntimeError("Native MNP10 evidence missing")

            except Exception as exc:
                result["mnp10_error"] = str(exc)
                result["success"] = False
                status = 1

        result["console_hidden_lines"] = live.hidden_lines

        if live.error:
            result["live_log_error"] = live.error

        if process is not None:
            result["returncode"] = process.returncode

            if (
                args.expected_bytes is not None
                and process.returncode != 0
            ):
                result["success"] = False
                status = 1

        if work is not None:
            try:
                for item in work.iterdir():
                    if (
                        item.is_file()
                        and not item.is_symlink()
                    ):
                        shutil.copy2(
                            item, directory / item.name
                        )

                shutil.rmtree(work)

            except Exception as exc:
                result["runtime_cleanup_error"] = str(exc)
                result["runtime_directory"] = str(work)
                result["success"] = False
                status = 1

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        result["capture"] = packet_capture.stop()

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\n===== RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    if archived != 0:
        return 1

    return status


def main():
    parser = argparse.ArgumentParser(
        description="D-Modem SIP runner"
    )

    parser.add_argument(
        "mode",
        nargs="?",
        default="v90",
        choices=MODES,
    )

    parser.add_argument(
        "--seconds", type=int, default=120
    )

    parser.add_argument(
        "--hold", type=int, default=3600
    )

    parser.add_argument(
        "--smoke", action="store_true"
    )

    parser.add_argument(
        "--expected-bytes",
        type=int,
        help="Exact payload size for automated binary echo",
    )

    add_option(parser)
    add_compression_option(parser)
    add_mnp10_option(parser)
    add_etc_option(parser)
    v92p.add_option(parser)
    v92p.add_answer_option(parser)
    srtp_policy.add_option(parser)
    add_isdn_option(parser)

    native_controls.add_answer_at(parser)
    native_controls.add_answer_dsp(parser)
    native_controls.add_sip_options(parser, "answer")
    dte_service.add_option(parser)
    ppp_server.add_options(parser)
    args = parser.parse_args()
    ppp_server.validate(args, parser)
    dte_service.validate(args, parser)

    if (
        args.expected_bytes is not None
        and args.expected_bytes <= 0
    ):
        parser.error("Expected bytes must be positive")

    if args.seconds <= 0 or args.hold <= 0:
        parser.error("Durations must be positive")

    try:
        return ppp_server.run_calls(args, run)
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
