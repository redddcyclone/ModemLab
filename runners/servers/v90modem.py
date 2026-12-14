"""v90modem SIP runner using separate control and data PTYs."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import serial

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "common"),
)

from configuration import ROOT, load_config, project_path
import v90_bearer
import v92_profiles as v92p
from error_control import (
    add_option, select_policy, policy_fields,
    configure_at, require_match,
    validate_server_policy,
)
from lab_cli import new_bundle, archive_bundle
import ppp_server
import dte_service
import native_controls
import sip_audio
from compression import add_compression_option, validate_compression
from call_summary import enable_reporting
from packet_capture import PacketCapture
from live_log import LiveLog, live_log_enabled
from dmodem import (
    at_command,
    wait_device,
    wait_connection,
    udp_available,
    free_udp_port,
    stop_process,
)


MODES = (
    "v21",
    "b103",
    "b212",
    "v23c",
    "v22",
    "v22bis",
    "v22-1200",
    "v32",
    "v32bis",
    "v34",
    "v90",
    "v91",
    "v92",
    "x2",
    "x2-symm",
    "k56",
) + tuple(v90_bearer.PROFILES)


def native_mode(mode):
    """Translate canonical names to upstream mode names."""
    if mode in v90_bearer.PROFILES:
        return v90_bearer.PROFILES[mode][0]
    return "v22" if mode == "v22bis" else mode


def open_pty(path):
    return serial.Serial(
        str(path),
        baudrate=115200,
        timeout=0.1,
        write_timeout=10,
        rtscts=False,
        xonxoff=False,
    )


def control_events(port, buffer, transcript):
    events = []

    if port.in_waiting:
        buffer.extend(
            port.read(port.in_waiting)
        )

    while True:
        boundaries = [
            i for i in (
                buffer.find(b"\r"),
                buffer.find(b"\n"),
            )
            if i >= 0
        ]

        if not boundaries:
            break

        end = min(boundaries)

        line = bytes(buffer[:end]).decode(
            "ascii", errors="replace"
        ).strip()

        del buffer[:end + 1]

        if not line:
            continue

        print(line, flush=True)
        transcript.write(line + "\n")
        transcript.flush()

        events.append(line)

    return events


def binary_echo(
    control, data, process, hold,
    transcript, result, mode=None,
):
    started = time.monotonic()
    last_report = started
    control_buffer = bytearray()

    print("\n[OK] Binary echo active", flush=True)

    result["data_end_reason"] = "hold_timeout"

    try:
        while time.monotonic() - started < hold:
            if process.poll() is not None:
                result["data_end_reason"] = (
                    "server_exited"
                )
                break

            events = control_events(
                control,
                control_buffer,
                transcript,
            )

            if any(
                line.startswith("NO CARRIER")
                for line in events
            ):
                result["data_end_reason"] = (
                    "no_carrier"
                )
                break

            payload = data.read(
                min(data.in_waiting or 1, 4096)
            )

            if payload:
                result["rx_bytes"] += len(payload)

                if mode in v90_bearer.COMPRESSED and not v90_bearer.compression_observed(result.get("bearer_diagnostics", [])):
                    # The split control PTY stays in AT mode during DATA.
                    result["bearer_diagnostics"] = v90_bearer.read_compression(
                        lambda command: at_command(control, command, transcript))

                written = data.write(payload)

                result["tx_bytes"] += written

                if written != len(payload):
                    raise RuntimeError(
                        "Incomplete echo write"
                    )

            now = time.monotonic()

            if now - last_report >= 5:
                print(
                    f"RX={result['rx_bytes']} bytes "
                    f"TX={result['tx_bytes']} bytes",
                    flush=True,
                )
                last_report = now

    except serial.SerialException:
        if process.poll() is not None:
            result["data_end_reason"] = "server_exited"
        else:
            raise

    finally:
        result["data_seconds"] = round(
            time.monotonic() - started, 3
        )


def run(args):
    config = load_config()

    args.error_control = validate_server_policy(
        "v90modem",
        select_policy(config, args.error_control),
        args.mode,
    )

    compression = validate_compression(getattr(args, "compression", "auto"), "v90modem", "v90modem", args.mode, args.error_control)
    server = config["servers"]["v90modem"]
    audio = sip_audio.settings(args, "v90modem", "v90modem")
    sip_audio.v90_options(audio, args.mode, {})

    pcm_upstream = v92p.pcm_offer("v90modem", args.mode, getattr(args, "pcm_upstream", None))

    if pcm_upstream and args.mode != "v92":
        raise ValueError("PCM upstream requires V.92")

    repository = project_path(
        server["repository"]
    )

    binary = repository / "sip_v90_modem"

    if (
        not binary.is_file()
        or not os.access(binary, os.X_OK)
    ):
        raise RuntimeError(
            "v90modem binary unavailable; "
            "run ./lab build v90modem"
        )

    sip_port = (
        free_udp_port()
        if args.smoke
        else int(server["sip_port"])
    )

    if not udp_available(sip_port):
        raise RuntimeError(
            f"SIP UDP port occupied: {sip_port}"
        )

    revision = subprocess.check_output(
        [
            "git", "-C", str(repository),
            "rev-parse", "HEAD",
        ],
        text=True,
    ).strip()

    directory = new_bundle(
        config, f"v90modem-{args.mode}"
    )

    control_path = directory / "control.pty"
    data_path = directory / "data.pty"

    process = None
    control = None
    data = None

    packet_capture = PacketCapture(
        config,
        directory,
        server="v90modem",
        smoke=args.smoke,
        loopback=args.smoke,
    )

    result = {
        "server": "v90modem",
        **policy_fields(args.error_control),
        "revision": revision,
        "mode_requested": args.mode,
        "sip_audio_requested": audio,
        "pcm_upstream_requested": pcm_upstream,
        "extension": server["extension"],
        "sip_port": sip_port,
        "smoke_test": args.smoke,
        "sip_socket_observed": False,
        "control_pty_ready": False,
        "data_pty_ready": False,
        "at_ready": False,
        "connected": False,
        "rx_bytes": 0,
        "tx_bytes": 0,
        "interrupted": False,
        "success": False,
    }

    started = time.monotonic()

    live = LiveLog(
        directory / "server.log",
        enabled=live_log_enabled(default=not args.smoke),
    )

    live.start()

    try:
        packet_capture.start()

        bind_address = (
            "127.0.0.1"
            if args.smoke
            else server.get(
                "listen_address",
                "127.0.0.1",
            )
        )

        connect_timeout = int(
            config.get("testing", {}).get(
                "handshake_timeout", 90
            )
        )

        if not 1 <= connect_timeout <= 255:
            raise ValueError(
                "v90modem handshake timeout "
                "must be between 1 and 255 seconds"
            )

        env = os.environ.copy()

        # Prevent inherited experimental settings
        # from changing the upstream modem behavior.
        for key in list(env):
            if key.startswith((
                "ME_", "VPCM_", "V90_", "V92_",
            )):
                env.pop(key, None)

        v90_bearer.apply_environment(env, args.mode)

        if pcm_upstream:
            env["ME_V90_ROLE"] = "digital"
            env["ME_V92_PCM_UPSTREAM"] = "1"

        extra_dsp = native_controls.dsp_environment(getattr(args, "answer_dsp", []), "v90modem")
        env.update(extra_dsp)
        result["native_dsp_overrides"] = extra_dsp

        if config.get("capture", {}).get("audio", True):
            media_directory = directory / "media"
            media_directory.mkdir()

            env["VPCM_G711_TAP_DIR"] = str(media_directory)

        command = [
            str(binary),
            "--username", "v90modem",
            "--bind-addr", str(bind_address),
            "--local-port", str(sip_port),
            "--rtp-port", str(
                0 if args.smoke
                else server.get("rtp_port", 0)
            ),
            "--control-link", str(control_path),
            "--data-link", str(data_path),
            "--mode", native_mode(args.mode),
            "--auto-answer", "0",
            "--connect-timeout", str(connect_timeout),
            "--exit-after-call",
            "--verbose",
        ]

        command.extend(sip_audio.v90_options(audio, args.mode, env))

        print(f"v90modem: {args.mode}")
        print(f"Revision: {revision[:12]}")
        print(f"SIP UDP: {sip_port}")
        print(f"Bind address: {bind_address}")
        print("Separate control and data PTYs")
        print("Ctrl+C to stop\n", flush=True)

        (directory / "command.json").write_text(
            json.dumps(command, indent=2) + "\n",
            encoding="utf-8",
        )

        with (directory / "server.log").open("wb") as log:
            with (directory / "serial.log").open(
                "w", encoding="utf-8"
            ) as transcript:

                process = subprocess.Popen(
                    command,
                    cwd=str(directory),
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )

                wait_device(process, control_path)
                wait_device(process, data_path)

                control = open_pty(control_path)
                result["control_pty_ready"] = True

                data = open_pty(data_path)
                result["data_pty_ready"] = True

                control.reset_input_buffer()
                data.reset_input_buffer()

                for command in (
                    "AT",
                    "ATE0Q0V1",
                    "ATS0=0",
                    "AT+MS?",
                ):
                    at_command(
                        control,
                        command,
                        transcript,
                    )

                v90_bearer.configure(args.mode, lambda command: at_command(control, command, transcript))
                enable_reporting(lambda command: at_command(control, command, transcript))

                configure_at(
                    lambda command: at_command(
                        control, command, transcript
                    ),
                    args.error_control,
                    result,
                )

                result["compression_configuration"] = native_controls.v90_compression(compression, args.error_control, args.mode, lambda text: at_command(control, text, transcript))
                result["compression_requested"] = compression
                result["answer_at"] = native_controls.at_commands(getattr(args, "answer_at", []))
                for text in result["answer_at"]:
                    at_command(control, text, transcript)
                result["at_ready"] = True

                deadline = time.monotonic() + 10

                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(
                            "v90modem exited during startup"
                        )

                    if not udp_available(sip_port):
                        result["sip_socket_observed"] = True
                        break

                    time.sleep(0.1)

                if not result["sip_socket_observed"]:
                    raise RuntimeError(
                        "SIP socket not observed"
                    )

                print(
                    "\n[OK] SIP and both PTYs ready",
                    flush=True,
                )

                if args.smoke:
                    result["success"] = True

                else:
                    print(
                        "Waiting for a call on extension "
                        f"{server['extension']}...",
                        flush=True,
                    )

                    result["connect"] = wait_connection(
                        control,
                        process,
                        args.seconds,
                        transcript,
                        result,
                    )

                    result["connected"] = True
                    require_match(result)

                    if dte_service.enabled(args):
                        session = dte_service.session(args, directory)
                        buffer = bytearray()
                        def carrier_lost():
                            return any(line.startswith("NO CARRIER") for line in
                                       control_events(control, buffer, transcript))
                        result[dte_service.result_key(args)] = session.serve_serial(data, process, args.hold, carrier_lost)
                        if result[dte_service.result_key(args)]["end_reason"] == "interrupted":
                            result["interrupted"] = True
                        result["success"] = result[dte_service.result_key(args)]["success"]
                    else:
                        binary_echo(
                            control,
                            data,
                            process,
                            args.hold,
                            transcript,
                            result, mode=args.mode,
                        )
                        result["success"] = (
                            result["rx_bytes"]
                            == result["tx_bytes"]
                            and process.poll() in (None, 0)
                        )

    except KeyboardInterrupt:
        result["interrupted"] = True
        result["success"] = False

        print("\n[INFO] Interrupted", flush=True)

    except Exception as exc:
        result["error"] = str(exc)
        result["success"] = False

        print(f"[ERROR] {exc}", flush=True)

    finally:
        # Close the modem process before archiving
        # recordings and log files.
        try:
            if (
                process is not None
                and not args.smoke
                and result.get("data_end_reason") == "no_carrier"
            ):
                try:
                    process.wait(timeout=5)
                    result["natural_shutdown"] = True

                except subprocess.TimeoutExpired:
                    result["natural_shutdown"] = False
                    result["shutdown_timeout"] = True
                    result["success"] = False

                    print(
                        "[WARNING] Native shutdown timeout",
                        flush=True,
                    )

            stop_requested = (
                process is not None
                and process.poll() is None
            )

            result["native_stop_requested"] = stop_requested

            stop_process(process)

        finally:
            live.stop()

        if live.error:
            result["live_log_error"] = live.error

        if process is not None:
            result["returncode"] = process.returncode

            expected_smoke_stop = (
                args.smoke
                and result.get("native_stop_requested", False)
                and process.returncode == -signal.SIGTERM
            )

            if (
                process.returncode != 0
                and not expected_smoke_stop
                and not (args.ppp and result.get("ppp", {}).get("success")
                         and stop_requested and process.returncode == -signal.SIGTERM)
            ):
                result["success"] = False
                result["native_process_error"] = (
                    f"Unexpected native return code: "
                    f"{process.returncode}"
                )

                print(
                    "[ERROR] "
                    + result["native_process_error"],
                    flush=True,
                )

        for port in (control, data):
            if port is not None:
                try:
                    port.close()
                except Exception as exc:
                    result["close_error"] = str(exc)
                    result["success"] = False

        for path in (control_path, data_path):
            if path.is_symlink():
                path.unlink()

        result["elapsed_seconds"] = round(
            time.monotonic() - started, 3
        )

        if args.mode in v90_bearer.PROFILES and not args.smoke:
            path = directory / "server.log"
            result["v90_bearer"] = v90_bearer.observe(args.mode, result.get("connect"),
                path.read_text(errors="replace") if path.is_file() else "",
                result.get("bearer_diagnostics", []))
            if not result["v90_bearer"]["verified"]:
                result["success"] = False
                result["v90_bearer_error"] = "Native bearer evidence missing"

        if audio:
            path = directory / "server.log"
            result["sip_audio"] = sip_audio.observe_v90(path.read_text(errors="replace") if path.is_file() else "", audio)
        result["capture"] = packet_capture.stop()

        (directory / "result.json").write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    print("\n===== RESULT =====")
    print(json.dumps(result, indent=2))

    archived = archive_bundle(directory)

    return (
        0 if result["success"] and archived == 0
        else 1
    )


def main():
    parser = argparse.ArgumentParser(
        description="v90modem SIP runner"
    )

    parser.add_argument(
        "mode",
        nargs="?",
        default="v90",
        choices=MODES,
    )

    parser.add_argument(
        "--seconds",
        type=int,
        default=120,
    )

    parser.add_argument(
        "--hold",
        type=int,
        default=3600,
    )

    parser.add_argument(
        "--smoke",
        action="store_true",
    )

    v92p.add_pcm_option(parser)

    add_option(parser)

    add_compression_option(parser)
    native_controls.add_answer_at(parser)
    native_controls.add_answer_dsp(parser)
    sip_audio.add_option(parser)
    dte_service.add_option(parser)
    ppp_server.add_options(parser)
    args = parser.parse_args()
    ppp_server.validate(args, parser)
    dte_service.validate(args, parser)

    if args.seconds <= 0 or args.hold <= 0:
        parser.error("Durations must be positive")

    try:
        return ppp_server.run_calls(args, run)

    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
